from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import logging
import threading

from pydantic import TypeAdapter
import requests
from requests.adapters import HTTPAdapter

from cairn.server.models import Intent, ProjectDetail, ProjectSummary, Settings

LOG = logging.getLogger(__name__)


class ProtocolError(RuntimeError):
    def __init__(self, message: str, status_code: int, response_text: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.response_text = response_text


@dataclass(slots=True)
class ApiResult:
    status_code: int
    data: Any | None = None
    text: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


class CairnClient:
    def __init__(self, base_url: str, timeout: float = 10.0):
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._summary_adapter = TypeAdapter(list[ProjectSummary])
        self._local = threading.local()
        self._sessions: dict[int, requests.Session] = {}
        self._sessions_lock = threading.Lock()

    def close(self) -> None:
        with self._sessions_lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.close()

    def list_projects(self) -> list[ProjectSummary]:
        response = self._session().get(self._url("/projects"), timeout=self._timeout)
        response.raise_for_status()
        return self._summary_adapter.validate_python(response.json())

    def get_project(self, project_id: str) -> ProjectDetail:
        response = self._session().get(self._url(f"/projects/{project_id}"), timeout=self._timeout)
        response.raise_for_status()
        return ProjectDetail.model_validate(response.json())

    def get_settings(self) -> Settings:
        response = self._session().get(self._url("/settings"), timeout=self._timeout)
        response.raise_for_status()
        return Settings.model_validate(response.json())

    def export_project(self, project_id: str) -> str:
        response = self._session().get(
            self._url(f"/projects/{project_id}/export"),
            params={"format": "yaml"},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.text

    def export_techniques(self, project_id: str) -> str:
        """M8：该项目的分类技法卡块（无分类/无卡时为空串）。失败宽松——知识库
        是锦上添花，拿不到就拿静态技法要点，绝不能让任务因此失败。"""
        try:
            response = self._session().get(
                self._url(f"/projects/{project_id}/export"),
                params={"format": "techniques"},
                timeout=self._timeout,
            )
            if response.status_code == 200:
                return response.text
            LOG.warning(
                "techniques export failed project=%s status=%s", project_id, response.status_code
            )
        except requests.RequestException as exc:
            LOG.warning("techniques export unreachable project=%s: %s", project_id, exc)
        return ""

    def kb_hint(self, project_id: str) -> str:
        """P2：按题面信号在 KB 命中的章节块（/kb/hint 的 block 字段）。

        与 export_techniques 同款宽松纪律：KB 缺失、网络抖动、字段缺失
        一律返回空串，任务照跑。"""
        try:
            response = self._session().get(
                self._url("/kb/hint"),
                params={"project_id": project_id},
                timeout=self._timeout,
            )
            if response.status_code == 200:
                payload = response.json()
                return str(payload.get("block") or "")
            LOG.warning("kb hint failed project=%s status=%s", project_id, response.status_code)
        except (requests.RequestException, ValueError) as exc:
            LOG.warning("kb hint unreachable project=%s: %s", project_id, exc)
        return ""

    def get_events(
        self,
        *,
        since_id: int = 0,
        include_kind: str | None = None,
        limit: int = 50,
        latest: bool = False,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if latest:
            params["latest"] = "true"
        else:
            params["since_id"] = since_id
        if include_kind:
            params["include_kind"] = include_kind
        response = self._session().get(self._url("/events"), params=params, timeout=self._timeout)
        response.raise_for_status()
        return list(response.json())

    def get_dispatch_config(self) -> ApiResult:
        return self._request_json("GET", "/config/dispatch", json={})

    def post_event(
        self,
        kind: str,
        payload: dict[str, Any],
        project_id: str | None = None,
        challenge_id: str | None = None,
    ) -> ApiResult:
        return self._request_json(
            "POST",
            "/events",
            json={
                "kind": kind,
                "project_id": project_id,
                "challenge_id": challenge_id,
                "payload": payload,
            },
        )

    def heartbeat(self, project_id: str, intent_id: str, worker: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/intents/{intent_id}/heartbeat",
            json={"worker": worker},
        )

    def claim_reason(self, project_id: str, worker: str, trigger: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/reason/claim",
            json={"worker": worker, "trigger": trigger},
        )

    def reason_heartbeat(self, project_id: str, worker: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/reason/heartbeat",
            json={"worker": worker},
        )

    def release_reason(self, project_id: str, worker: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/reason/release",
            json={"worker": worker},
        )

    def release(self, project_id: str, intent_id: str, worker: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/intents/{intent_id}/release",
            json={"worker": worker},
        )

    def conclude(self, project_id: str, intent_id: str, worker: str, description: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/intents/{intent_id}/conclude",
            json={"worker": worker, "description": description},
        )

    def complete(self, project_id: str, from_ids: list[str], description: str, worker: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/complete",
            json={"from": from_ids, "description": description, "worker": worker},
        )

    def create_intent(self, project_id: str, from_ids: list[str], description: str, creator: str) -> ApiResult:
        return self._request_json(
            "POST",
            f"/projects/{project_id}/intents",
            json={"from": from_ids, "description": description, "creator": creator, "worker": None},
        )

    def _request_json(self, method: str, path: str, json: dict[str, Any]) -> ApiResult:
        try:
            response = self._session().request(
                method,
                self._url(path),
                json=json,
                timeout=self._timeout,
            )
        except requests.RequestException as exc:
            LOG.warning("request failed method=%s path=%s error=%s", method, path, exc)
            return ApiResult(status_code=0, text=str(exc))
        data: Any | None = None
        if response.headers.get("content-type", "").startswith("application/json"):
            data = response.json()
        return ApiResult(status_code=response.status_code, data=data, text=response.text)

    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is not None:
            return session

        session = requests.Session()
        adapter = HTTPAdapter(pool_connections=64, pool_maxsize=64, pool_block=False)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        self._local.session = session
        with self._sessions_lock:
            self._sessions[threading.get_ident()] = session
        return session
