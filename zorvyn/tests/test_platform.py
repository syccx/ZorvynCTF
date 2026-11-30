"""平台绑定（CTFd/GZCTF）配置 CRUD、flag 回传与 SSE 推流的行为测试。"""

from __future__ import annotations

import asyncio
import json

import requests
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


def _create_competition(client: TestClient, name: str = "Platform CTF") -> str:
    response = client.post("/competitions", json={"name": name, "notes": "platform test"})
    assert response.status_code == 201
    return response.json()["id"]


def _create_challenge(client: TestClient, competition_id: str) -> str:
    response = client.post(
        "/challenges",
        json={
            "competition_id": competition_id,
            "title": "Baby SQLi",
            "category": "web",
            "points": 100,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _set_remote_id(challenge_id: str, remote_id: str) -> None:
    from zorvyn.server.db import get_conn

    with get_conn() as conn:
        conn.execute(
            "UPDATE challenges SET platform_remote_id = ? WHERE id = ?",
            (remote_id, challenge_id),
        )


def _bind(client: TestClient, competition_id: str, **overrides) -> dict:
    payload = {
        "platform": "gzctf",
        "base_url": "https://gz.example.com",
        "token": "saved-token-123",
        "auto_submit": False,
    }
    payload.update(overrides)
    response = client.put(f"/competitions/{competition_id}/platform", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_platform_config_crud_with_mask_and_sentinel(client: TestClient) -> None:
    competition_id = _create_competition(client)

    view = client.get(f"/competitions/{competition_id}/platform").json()
    assert view == {
        "platform": "none",
        "base_url": "",
        "token_masked": "",
        "auto_submit": False,
        "auto_sync_minutes": 0,
        "last_sync_at": None,
    }

    view = _bind(
        client,
        competition_id,
        token="abc123secret",
        auto_submit=True,
    )
    assert view["platform"] == "gzctf"
    assert view["base_url"] == "https://gz.example.com"
    assert view["token_masked"] == "abc***et"
    assert view["auto_submit"] is True

    # 掩码哨兵 = 未修改；回显掩码不变说明旧 token 还在。
    view = _bind(client, competition_id, token="***", base_url="https://gz2.example.com/")
    assert view["token_masked"] == "abc***et"
    assert view["base_url"] == "https://gz2.example.com"

    # 显式新 token 覆盖。
    view = _bind(client, competition_id, token="zz999tail")
    assert view["token_masked"] == "zz9***il"

    # 空串 = 清除 token。
    view = _bind(client, competition_id, token="")
    assert view["token_masked"] == ""

    # 切回 none 清空全部绑定。
    view = _bind(
        client,
        competition_id,
        platform="none",
        base_url="https://ignored.example.com",
        token="whatever",
        auto_submit=True,
    )
    assert view == {
        "platform": "none",
        "base_url": "",
        "token_masked": "",
        "auto_submit": False,
        "auto_sync_minutes": 0,
        "last_sync_at": None,
    }

    # 非 none 时 base_url 必须是 http(s)。
    response = client.put(
        f"/competitions/{competition_id}/platform",
        json={"platform": "ctfd", "base_url": "ftp://nope", "token": None, "auto_submit": False},
    )
    assert response.status_code == 422


def test_manual_submit_guardrails_then_success(client: TestClient, monkeypatch) -> None:
    competition_id = _create_competition(client)
    challenge_id = _create_challenge(client, competition_id)
    submit_url = f"/challenges/{challenge_id}/platform/submit"

    # 未绑定平台。
    assert client.post(submit_url, json={"flag": "flag{x}"}).status_code == 409

    _bind(client, competition_id, token="tok-abcdef", auto_submit=False)

    # 本地建题没有平台远端 id。
    assert client.post(submit_url, json={"flag": "flag{x}"}).status_code == 409

    _set_remote_id(challenge_id, "guid-007")

    # 没有 body flag，也没有已验证正确的本地记录。
    assert client.post(submit_url).status_code == 409
    # 错误记录不算数：只有 correct 的本地记录能作为回传来源。
    assert client.post(
        f"/challenges/{challenge_id}/flags",
        json={"flag": "flag{wrong}", "result": "wrong"},
    ).status_code == 201
    assert client.post(submit_url).status_code == 409

    from zorvyn.server.routers import ctf as ctf_router

    calls: list[tuple] = []

    def fake_submit_flag(platform, base_url, token, remote_id, flag):
        calls.append((platform, base_url, token, remote_id, flag))
        return {"ok": True, "status": "correct", "detail": ""}

    monkeypatch.setattr(ctf_router, "submit_flag", fake_submit_flag)

    # body.flag 优先。
    response = client.post(submit_url, json={"flag": "flag{manual}"})
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert calls[-1] == ("gzctf", "https://gz.example.com", "tok-abcdef", "guid-007", "flag{manual}")

    # 记录正确 flag 后，不带 body 也能用最新正确记录回传。
    response = client.post(
        f"/challenges/{challenge_id}/flags",
        json={"flag": "flag{real}", "result": "correct", "note": "verified"},
    )
    assert response.status_code == 201, response.text

    response = client.post(submit_url)
    assert response.status_code == 200
    assert calls[-1][-1] == "flag{real}"

    submitted = [
        event
        for event in client.get("/events").json()
        if event["kind"] == "platform.submitted"
    ]
    assert [event["payload"]["flag"] for event in submitted] == ["flag{manual}", "flag{real}"]
    assert all(event["payload"]["auto"] is False for event in submitted)


def test_auto_submit_fires_on_correct_flag(client: TestClient, monkeypatch) -> None:
    competition_id = _create_competition(client)
    challenge_id = _create_challenge(client, competition_id)
    _bind(client, competition_id, auto_submit=True)
    _set_remote_id(challenge_id, "guid-008")

    from zorvyn.server.routers import ctf as ctf_router

    calls: list[tuple] = []

    def fake_submit_flag(platform, base_url, token, remote_id, flag):
        calls.append((platform, base_url, token, remote_id, flag))
        return {"ok": True, "status": "correct", "detail": ""}

    monkeypatch.setattr(ctf_router, "submit_flag", fake_submit_flag)

    response = client.post(
        f"/challenges/{challenge_id}/flags",
        json={"flag": "flag{auto}", "result": "correct"},
    )
    assert response.status_code == 201, response.text
    assert calls == [("gzctf", "https://gz.example.com", "saved-token-123", "guid-008", "flag{auto}")]

    submitted = [
        event
        for event in client.get("/events").json()
        if event["kind"] == "platform.submitted"
    ]
    assert len(submitted) == 1
    payload = submitted[0]["payload"]
    assert payload["auto"] is True and payload["ok"] is True
    assert payload["platform"] == "gzctf"


def test_platform_test_endpoint_falls_back_to_saved_config(
    client: TestClient, monkeypatch
) -> None:
    competition_id = _create_competition(client)

    # 未绑定且 body 没给 platform。
    assert client.post(f"/competitions/{competition_id}/platform/test").status_code == 409

    from zorvyn.server.routers import ctf as ctf_router

    calls: list[tuple] = []
    monkeypatch.setattr(
        ctf_router,
        "test_connection",
        lambda platform, base_url, token: calls.append((platform, base_url, token))
        or {"ok": True, "detail": "fake"},
    )

    _bind(client, competition_id, token="saved-token-123")

    # 无 body / 掩码 / 空串 → 都回退已保存配置。
    assert client.post(f"/competitions/{competition_id}/platform/test").status_code == 200
    assert client.post(
        f"/competitions/{competition_id}/platform/test", json={"token": "***"}
    ).status_code == 200
    assert calls[-2:] == [
        ("gzctf", "https://gz.example.com", "saved-token-123"),
        ("gzctf", "https://gz.example.com", "saved-token-123"),
    ]

    # 表单显式值优先（URL 去尾部斜杠）。
    response = client.post(
        f"/competitions/{competition_id}/platform/test",
        json={"base_url": "https://other.example.com/", "token": "fresh-token"},
    )
    assert response.status_code == 200
    assert calls[-1] == ("gzctf", "https://other.example.com", "fresh-token")


class _FakeResponse:
    def __init__(self, *, ok: bool, status_code: int = 200, payload=None, text: str = "") -> None:
        self.ok = ok
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def test_test_connection_probes_gzctf_auth_modes(monkeypatch) -> None:
    from zorvyn.server import platform as platform_client

    # bearer 直接通过。
    seen: list[dict] = []

    def ok_get(url, headers=None, timeout=None):
        seen.append(dict(headers or {}))
        return _FakeResponse(ok=True, payload={"data": [{"id": 1}, {"id": 2}]})

    monkeypatch.setattr(platform_client.requests, "get", ok_get)
    result = platform_client.test_connection("gzctf", "https://gz.example.com", "tok")
    assert result["ok"] is True and result["auth_mode"] == "bearer"
    assert result["challenge_count"] == 2
    assert seen[0]["Authorization"] == "Bearer tok"

    # bearer 401 → basic 回退被接受。
    responses = [
        _FakeResponse(ok=False, status_code=401, text="unauthorized"),
        _FakeResponse(ok=True, payload={"data": {"results": [1, 2, 3]}}),
    ]
    captured: list[dict] = []

    def two_step_get(url, headers=None, timeout=None):
        captured.append(dict(headers or {}))
        return responses.pop(0)

    monkeypatch.setattr(platform_client.requests, "get", two_step_get)
    result = platform_client.test_connection("gzctf", "https://gz.example.com", "tok")
    assert result["ok"] is True and result["auth_mode"] == "basic"
    assert result["challenge_count"] == 3
    assert "Basic " in captured[1]["Authorization"]

    # 全部 401 → 拒绝。
    monkeypatch.setattr(
        platform_client.requests,
        "get",
        lambda url, headers=None, timeout=None: _FakeResponse(
            ok=False, status_code=401, text="denied"
        ),
    )
    result = platform_client.test_connection("gzctf", "https://gz.example.com", "tok")
    assert result["ok"] is False and "401" in result["detail"]

    # 网络异常 → 不可达。
    def boom(url, headers=None, timeout=None):
        raise requests.RequestException("connection refused")

    monkeypatch.setattr(platform_client.requests, "get", boom)
    result = platform_client.test_connection("ctfd", "https://ctfd.example.com", "tok")
    assert result["ok"] is False and "不可达" in result["detail"]

    # CTFd 用 Token 头；缺地址直接失败。
    seen.clear()
    monkeypatch.setattr(platform_client.requests, "get", ok_get)
    result = platform_client.test_connection("ctfd", "https://ctfd.example.com", "tok")
    assert result["ok"] is True and result["auth_mode"] == "token"
    assert seen[0]["Authorization"] == "Token tok"
    assert platform_client.test_connection("ctfd", "", "tok")["ok"] is False


def test_events_stream_pushes_matching_kind(client: TestClient) -> None:
    project_payload = {"kind": "task.dispatched", "project_id": "proj_001", "payload": {}}
    assert client.post("/events", json=project_payload).status_code == 201
    assert (
        client.post(
            "/events",
            json={"kind": "task.output", "project_id": "proj_001", "payload": {"text": "hi"}},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/events",
            json={"kind": "task.output", "project_id": "proj_002", "payload": {"text": "other"}},
        ).status_code
        == 201
    )

    # TestClient 的流式代理要等响应结束才吐块，这里直接消费
    # StreamingResponse 的 body_iterator 验证推流语义（真实浏览器链路已另行验证）。
    from zorvyn.server.routers import events as events_router

    response = events_router.stream_events(
        since_id=0,
        project_id="proj_001",
        challenge_id=None,
        exclude_kind=None,
        include_kind="task.output",
    )
    assert response.status_code == 200
    assert response.media_type == "text/event-stream"

    async def _first_chunk() -> str:
        iterator = response.body_iterator
        try:
            chunk = await asyncio.wait_for(iterator.__anext__(), timeout=5)
        finally:
            await iterator.aclose()
        return chunk.decode() if isinstance(chunk, bytes) else str(chunk)

    chunk = asyncio.run(_first_chunk())
    assert chunk.startswith("data: ")
    event = json.loads(chunk[len("data: ") :])
    assert event["kind"] == "task.output"
    assert event["project_id"] == "proj_001"

    # 列表端点的 include_kind 过滤语义一致。
    listed = client.get(
        "/events", params={"include_kind": "task.output", "project_id": "proj_001"}
    ).json()
    assert listed and all(
        event["kind"] == "task.output" and event["project_id"] == "proj_001"
        for event in listed
    )
