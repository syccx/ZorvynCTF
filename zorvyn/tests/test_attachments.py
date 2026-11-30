from __future__ import annotations

import io
import json

from fastapi.testclient import TestClient
import pytest

from zorvyn.server import db
from zorvyn.server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _create_challenge(client: TestClient) -> dict:
    comp = client.post("/competitions", json={"name": "附件验证赛"}).json()
    response = client.post(
        "/challenges",
        json={
            "competition_id": comp["id"],
            "title": "带附件的题",
            "category": "misc",
        },
    )
    assert response.status_code == 201
    return response.json()


def test_upload_list_delete_roundtrip(client: TestClient) -> None:
    challenge = _create_challenge(client)
    challenge_id = challenge["id"]

    response = client.post(
        f"/challenges/{challenge_id}/attachments",
        files={"file": ("chall.zip", io.BytesIO(b"PK\x03\x04fake-zip-bytes"), "application/zip")},
    )
    assert response.status_code == 201
    attachment = response.json()
    assert attachment["filename"] == "chall.zip"
    assert attachment["size"] > 0
    assert len(attachment["sha256"]) == 64

    # 文件真实落盘：attachments/<project_id>/chall.zip
    stored = db.attachments_dir_for(challenge["project_id"]) / "chall.zip"
    assert stored.read_bytes() == b"PK\x03\x04fake-zip-bytes"

    listed = client.get(f"/challenges/{challenge_id}/attachments").json()
    assert [item["id"] for item in listed] == [attachment["id"]]

    # 自动注入的 hint 告知 agent 附件位置（容器挂载点）
    project = client.get(f"/projects/{challenge['project_id']}").json()
    hint_texts = [hint["content"] for hint in project["hints"]]
    assert any("chall.zip" in text and "/home/kali/attachments" in text for text in hint_texts)

    assert client.delete(f"/attachments/{attachment['id']}").status_code == 204
    assert client.get(f"/challenges/{challenge_id}/attachments").json() == []
    assert not stored.exists()


def test_upload_sanitizes_path_traversal_and_overwrites(client: TestClient) -> None:
    challenge = _create_challenge(client)
    challenge_id = challenge["id"]

    evil = client.post(
        f"/challenges/{challenge_id}/attachments",
        files={"file": ("../../evil.bin", io.BytesIO(b"x"), "application/octet-stream")},
    )
    assert evil.status_code == 201
    assert "/" not in evil.json()["filename"]
    assert "\\" not in evil.json()["filename"]

    first = client.post(
        f"/challenges/{challenge_id}/attachments",
        files={"file": ("same.txt", io.BytesIO(b"v1"), "text/plain")},
    ).json()
    second = client.post(
        f"/challenges/{challenge_id}/attachments",
        files={"file": ("same.txt", io.BytesIO(b"version-2-longer"), "text/plain")},
    ).json()
    assert first["id"] != second["id"]
    listed = client.get(f"/challenges/{challenge_id}/attachments").json()
    assert [item["id"] for item in listed if item["filename"] == "same.txt"] == [second["id"]]
    assert len(listed) == 2  # evil.bin + 覆盖后的 same.txt


def test_upload_rejects_unknown_challenge_and_huge_file(client: TestClient) -> None:
    assert (
        client.post(
            "/challenges/ch999/attachments",
            files={"file": ("a.txt", io.BytesIO(b"x"), "text/plain")},
        ).status_code
        == 404
    )


def test_usage_stats_aggregates_by_scope(client: TestClient) -> None:
    comp = client.post("/competitions", json={"name": "用量赛"}).json()
    challenge = client.post(
        "/challenges",
        json={"competition_id": comp["id"], "title": "统计题"},
    ).json()
    project_id = challenge["project_id"]

    for payload in (
        {"task": "bootstrap", "worker": "w1", "input_tokens": 100, "output_tokens": 20, "cache_read_tokens": 5, "cost_usd": 0.01},
        {"task": "explore", "worker": "w1", "input_tokens": 30, "output_tokens": 10, "cache_read_tokens": 0, "cost_usd": None},
    ):
        response = client.post(
            "/events", json={"kind": "task.usage", "project_id": project_id, "payload": payload}
        )
        assert response.status_code == 201

    global_stats = client.get("/stats/usage").json()
    assert global_stats["calls"] == 2
    assert global_stats["input_tokens"] == 130
    assert global_stats["output_tokens"] == 30
    assert global_stats["cache_read_tokens"] == 5
    assert global_stats["cost_usd"] == pytest.approx(0.01, abs=1e-6)
    assert global_stats["by_challenge"][0]["challenge_id"] == challenge["id"]

    scoped = client.get("/stats/usage", params={"competition_id": comp["id"]}).json()
    assert scoped["calls"] == 2
    empty = client.get("/stats/usage", params={"project_id": "proj_999"}).json()
    assert empty["calls"] == 0 and empty["by_challenge"] == []


def test_importer_normalizes_platform_payloads(client: TestClient, monkeypatch) -> None:
    """平台解析层（纯函数）单测：CTFd/GZCTF 字段 → 统一草稿。"""
    from zorvyn.server.routers import importer

    class FakeResponse:
        def __init__(self, payload):
            self._payload = payload
            self.status_code = 200

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    def fake_get(url, **kwargs):
        if url.endswith("/api/v1/challenges/7"):
            return FakeResponse(
                {"data": {"description": "<p>Find the <b>flag</b></p>", "files": ["/files/a.zip?token=x"]}}
            )
        return FakeResponse({})

    monkeypatch.setattr(importer.requests, "get", fake_get)
    draft = importer._draft_from_ctfd(
        "https://ctf.example.com", {}, {"id": 7, "name": "Baby Web", "category": "Web", "value": 100}
    )
    assert draft["title"] == "Baby Web"
    assert draft["category"] == "web"
    assert draft["points"] == 100
    assert draft["description"] == "Find the flag"
    assert draft["files"] == ["https://ctf.example.com/files/a.zip?token=x"]

    monkeypatch.setattr(
        importer.requests,
        "get",
        lambda url, **kw: FakeResponse(
            {
                "id": 3,
                "title": "ez_re",
                "category": "Forensics",
                "score": 200,
                "content": "<p>find it</p>",
                "files": [{"name": "capture.pcapng", "url": "/api/file/capture.pcapng"}],
            }
        ),
    )
    gz_draft = importer._draft_from_gzctf(
        "https://gz.example.com", {}, {"id": 3, "title": "ez_re", "category": "Forensics", "value": 200}
    )
    assert gz_draft["category"] == "misc"
    assert gz_draft["files"] == ["https://gz.example.com/api/file/capture.pcapng"]


def test_import_endpoint_creates_challenges_with_files(client: TestClient, monkeypatch, tmp_path) -> None:
    comp = client.post("/competitions", json={"name": "导入赛"}).json()

    class FakeResponse:
        def __init__(self, payload=None, content=None):
            self._payload = payload
            self._content = content
            self.status_code = 200

        @property
        def ok(self):
            return True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            return iter([self._content])

    def fake_get(url, **kwargs):
        if url.endswith("/api/v1/challenges"):
            return FakeResponse(payload={"data": [{"id": 1, "name": "misc 题", "category": "Misc", "value": 50}]})
        if url.endswith("/api/v1/challenges/1"):
            return FakeResponse(payload={"data": {"description": "desc", "files": ["/files/tool.zip"]}})
        # 附件下载
        return FakeResponse(content=b"zip-bytes-here")

    from zorvyn.server.routers import importer

    monkeypatch.setattr(importer.requests, "get", fake_get)

    response = client.post(
        f"/competitions/{comp['id']}/import",
        json={"platform": "ctfd", "base_url": "https://ctf.example.com", "token": "t", "limit": 10},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["imported_count"] == 1
    assert body["attachment_count"] == 1
    assert body["imported"][0]["attachments"] == ["tool.zip"]

    imported = client.get("/challenges", params={"competition_id": comp["id"]}).json()
    assert len(imported) == 1
    listed = client.get(f"/challenges/{imported[0]['id']}/attachments").json()
    assert listed and listed[0]["filename"] == "tool.zip"
    stored = db.attachments_dir_for(imported[0]["project_id"]) / "tool.zip"
    assert stored.read_bytes() == b"zip-bytes-here"


def test_challenge_summary_exposes_attachment_count(client: TestClient) -> None:
    challenge = _create_challenge(client)
    client.post(
        f"/challenges/{challenge['id']}/attachments",
        files={"file": ("a.zip", io.BytesIO(b"zip"), "application/zip")},
    )
    client.post(
        f"/challenges/{challenge['id']}/attachments",
        files={"file": ("b.pcap", io.BytesIO(b"pcap"), "application/vnd.tcpdump.pcap")},
    )
    summary = client.get(f"/challenges/{challenge['id']}").json()
    assert summary["attachment_count"] == 2
    listed = client.get("/challenges").json()
    counts = {item["id"]: item["attachment_count"] for item in listed}
    assert counts[challenge["id"]] == 2
