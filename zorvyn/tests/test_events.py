from __future__ import annotations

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


def _create_project(client: TestClient, title: str = "test") -> str:
    response = client.post(
        "/projects",
        json={
            "title": title,
            "origin": "starting point",
            "goal": "finish",
            "hints": [{"content": "initial clue", "creator": "human"}],
        },
    )
    assert response.status_code == 201
    return response.json()["project"]["id"]


def _kinds(client: TestClient, project_id: str | None = None) -> list[str]:
    params = {"project_id": project_id} if project_id is not None else None
    response = client.get("/events", params=params)
    assert response.status_code == 200
    return [event["kind"] for event in response.json()]


def test_project_lifecycle_emits_events(client: TestClient) -> None:
    project_id = _create_project(client)
    kinds = _kinds(client, project_id)
    assert kinds[0] == "project.created"
    assert "hint.created" in kinds

    assert (
        client.post(
            f"/projects/{project_id}/intents",
            json={"from": ["origin"], "description": "investigate", "creator": "reasoner", "worker": None},
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/projects/{project_id}/intents/i001/heartbeat",
            json={"worker": "explorer"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/projects/{project_id}/intents/i001/conclude",
            json={"worker": "explorer", "description": "new fact"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/projects/{project_id}/complete",
            json={"from": ["f001"], "description": "solved", "worker": "reasoner"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/projects/{project_id}/reopen",
            json={"description": "human correction", "creator": "human"},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/projects/{project_id}/status",
            json={"status": "stopped"},
        ).status_code
        == 200
    )

    kinds = _kinds(client, project_id)
    for expected in (
        "intent.created",
        "intent.concluded",
        "project.completed",
        "project.reopened",
        "project.status_changed",
    ):
        assert expected in kinds

    assert client.delete(f"/projects/{project_id}").status_code == 204
    deleted = [e for e in client.get("/events").json() if e["kind"] == "project.deleted"]
    assert deleted and deleted[-1]["payload"]["project_id"] == project_id


def test_events_pagination_is_oldest_first_with_since_id_cursor(client: TestClient) -> None:
    for index in range(3):
        _create_project(client, title=f"p{index}")

    events = client.get("/events").json()
    ids = [event["id"] for event in events]
    assert ids == sorted(ids)
    assert len(ids) >= 3

    tail = client.get("/events", params={"since_id": ids[0]}).json()
    assert tail and all(event["id"] > ids[0] for event in tail)
    assert len(tail) == len(ids) - 1

    limited = client.get("/events", params={"limit": 1}).json()
    assert len(limited) == 1
    assert limited[0]["id"] == ids[0]


def test_events_exclude_kind_filters_high_volume_stream(client: TestClient) -> None:
    project_id = _create_project(client)
    assert client.post(
        "/events",
        json={"kind": "task.output", "payload": {"text": "thinking"}, "project_id": project_id},
    ).status_code == 201

    all_kinds = [event["kind"] for event in client.get("/events").json()]
    assert "task.output" in all_kinds

    filtered = client.get("/events", params={"exclude_kind": "task.output"}).json()
    assert filtered
    assert all(event["kind"] != "task.output" for event in filtered)

    latest = client.get(
        "/events", params={"latest": "true", "exclude_kind": "task.output", "limit": 100}
    ).json()
    assert all(event["kind"] != "task.output" for event in latest)


def test_events_latest_returns_newest_window_in_chronological_order(client: TestClient) -> None:
    for index in range(5):
        _create_project(client, title=f"p{index}")

    all_ids = [event["id"] for event in client.get("/events").json()]

    latest = client.get("/events", params={"latest": True, "limit": 2}).json()
    ids = [event["id"] for event in latest]
    # Newest two events, still sorted oldest -> newest for direct display.
    assert ids == sorted(ids)
    assert ids == all_ids[-2:]


def test_dispatcher_can_report_task_events(client: TestClient) -> None:
    response = client.post(
        "/events",
        json={
            "kind": "task.dispatched",
            "project_id": "proj_001",
            "payload": {"task_type": "explore", "worker": "mock-1"},
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "task.dispatched"
    assert body["project_id"] == "proj_001"
    assert body["payload"] == {"task_type": "explore", "worker": "mock-1"}

    finished = client.post(
        "/events",
        json={
            "kind": "task.finished",
            "project_id": "proj_001",
            "payload": {"task_type": "explore", "worker": "mock-1", "outcome": "success"},
        },
    )
    assert finished.status_code == 201

    project_events = client.get("/events", params={"project_id": "proj_001"}).json()
    assert [event["kind"] for event in project_events] == ["task.dispatched", "task.finished"]
