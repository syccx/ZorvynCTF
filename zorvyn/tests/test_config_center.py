from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from zorvyn.dispatcher.config import DispatchConfig
from zorvyn.server import db
from zorvyn.server.app import app


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setattr(db, "_db_path", None)
    db.configure(tmp_path / "zorvyn.db")
    with TestClient(app) as test_client:
        yield test_client


def _mock_worker(name: str = "mock-1", **overrides) -> dict:
    payload = {
        "name": name,
        "type": "mock",
        "task_types": ["bootstrap", "reason", "explore"],
        "max_running": 2,
        "priority": 0,
        "env": {},
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def _version(client: TestClient) -> int:
    return client.get("/config/version").json()["config_version"]


def test_config_center_seeded_defaults(client: TestClient) -> None:
    response = client.get("/config")
    assert response.status_code == 200
    body = response.json()
    assert body["workers"] == []
    assert body["runtime"]["execution"] == "container"
    assert body["container"]["image"].startswith("ghcr.io/")
    assert body["config_version"] == 1


def test_worker_crud_lifecycle_bumps_version(client: TestClient) -> None:
    created = client.post("/config/workers", json=_mock_worker())
    assert created.status_code == 201
    worker = created.json()
    assert worker["id"] == "w001"
    assert worker["enabled"] is True

    assert client.post("/config/workers", json=_mock_worker()).status_code == 409

    updated = client.put(
        f"/config/workers/{worker['id']}",
        json=_mock_worker(name="mock-1", max_running=5, enabled=False),
    )
    assert updated.status_code == 200
    assert updated.json()["max_running"] == 5
    assert updated.json()["enabled"] is False

    assert _version(client) >= 2

    assert client.delete(f"/config/workers/{worker['id']}").status_code == 204
    assert client.get("/config").json()["workers"] == []
    assert client.delete(f"/config/workers/{worker['id']}").status_code == 404


def test_secret_masking_round_trip_preserves_stored_token(client: TestClient) -> None:
    env = {
        "ANTHROPIC_MODEL": "claude-x",
        "ANTHROPIC_BASE_URL": "https://api.example.com",
        "ANTHROPIC_AUTH_TOKEN": "sk-secret-token-value",
    }
    created = client.post(
        "/config/workers", json=_mock_worker(name="llm", type="claudecode", env=env)
    )
    assert created.status_code == 201
    worker_id = created.json()["id"]

    masked = created.json()["env"]
    assert masked["ANTHROPIC_MODEL"] == "claude-x"
    assert masked["ANTHROPIC_AUTH_TOKEN"].endswith("***")
    assert "sk-secret-token-value" not in masked["ANTHROPIC_AUTH_TOKEN"]

    # Round-tripping the masked value must keep the stored secret.
    preserved = client.put(
        f"/config/workers/{worker_id}",
        json=_mock_worker(name="llm", type="claudecode", env=masked),
    )
    assert preserved.status_code == 200
    dispatch = client.get("/config/dispatch").json()
    assert dispatch["workers"][0]["env"]["ANTHROPIC_AUTH_TOKEN"] == "sk-secret-token-value"

    # Entering a fresh value replaces it.
    replaced = client.put(
        f"/config/workers/{worker_id}",
        json=_mock_worker(
            name="llm", type="claudecode", env={**masked, "ANTHROPIC_AUTH_TOKEN": "sk-brand-new-token"}
        ),
    )
    assert replaced.status_code == 200
    dispatch = client.get("/config/dispatch").json()
    assert dispatch["workers"][0]["env"]["ANTHROPIC_AUTH_TOKEN"] == "sk-brand-new-token"


def test_dispatch_endpoint_returns_from_payload_compatible_shape(client: TestClient) -> None:
    client.post("/config/workers", json=_mock_worker(name="active"))
    client.post("/config/workers", json=_mock_worker(name="disabled", enabled=False))

    response = client.get("/config/dispatch")
    assert response.status_code == 200
    payload = response.json()
    assert "server" not in payload
    assert set(payload) == {"runtime", "tasks", "container", "common_env", "workers"}
    # Only enabled workers ship to the dispatcher.
    assert [worker["name"] for worker in payload["workers"]] == ["active"]

    config = DispatchConfig.from_payload({**payload, "server": "http://127.0.0.1:8000"})
    assert config.workers[0].name == "active"


def test_container_mode_worker_missing_env_keys_is_rejected(client: TestClient) -> None:
    response = client.post("/config/workers", json=_mock_worker(name="llm", type="claudecode", env={}))
    assert response.status_code == 422


def test_put_config_updates_runtime_and_validates(client: TestClient) -> None:
    body = client.get("/config").json()
    body["runtime"]["max_workers"] = 4
    update = {key: body[key] for key in ("runtime", "tasks", "container", "local", "common_env")}
    response = client.put("/config", json=update)
    assert response.status_code == 200
    assert response.json()["runtime"]["max_workers"] == 4
    assert _version(client) >= 2

    body = client.get("/config").json()
    body["runtime"]["max_project_workers"] = body["runtime"]["max_workers"] + 10
    update = {key: body[key] for key in ("runtime", "tasks", "container", "local", "common_env")}
    assert client.put("/config", json=update).status_code == 422


def test_worker_test_connection_runs_mock_healthcheck(client: TestClient) -> None:
    created = client.post("/config/workers", json=_mock_worker())
    response = client.post(f"/config/workers/{created.json()['id']}/test")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["status"] == 200
    assert body["latency_ms"] >= 0


def test_dispatcher_status_tracks_poll_heartbeat(client: TestClient) -> None:
    # Fresh install: no dispatcher has polled yet -> offline, zero workers.
    status = client.get("/config/dispatcher-status").json()
    assert status["online"] is False
    assert status["last_poll_at"] is None
    assert status["enabled_workers"] == 0

    # A dispatcher config pull records the heartbeat.
    assert client.get("/config/dispatch").status_code == 200
    status = client.get("/config/dispatcher-status").json()
    assert status["online"] is True
    assert status["last_poll_at"] is not None
    assert status["seconds_since_poll"] is not None

    # Enabled workers are counted for the zero-worker warning.
    client.post("/config/workers", json=_mock_worker(enabled=False))
    status = client.get("/config/dispatcher-status").json()
    assert status["enabled_workers"] == 0


def test_dispatcher_status_offline_after_stale_heartbeat(client: TestClient) -> None:
    from datetime import datetime, timedelta, timezone

    client.get("/config/dispatch")
    stale = (datetime.now(timezone.utc) - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db.get_conn() as conn:
        conn.execute("UPDATE app_config SET dispatch_last_poll_at = ?", (stale,))
    status = client.get("/config/dispatcher-status").json()
    assert status["online"] is False
    assert status["seconds_since_poll"] >= 290
