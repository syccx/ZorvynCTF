from __future__ import annotations

import json

from zorvyn.dispatcher.config import WorkerConfig
from zorvyn.dispatcher.workers.base import DriverResult, RegexSessionDriver
from zorvyn.dispatcher.workers.health import HealthResult, http_ping, proxies_from_env


def _wire_api(env: dict[str, str]) -> str:
    """Wire protocol the provider endpoint speaks. Only "responses" is supported.

    codex CLI 0.118 removed wire_api="chat" entirely — passing it makes the CLI
    die at config parse ("`wire_api = \"chat\"` is no longer supported"), which
    read as an infinite dispatch/failed loop. FHL-style Chat-Completions-only
    gateways 502 on /responses from raw HTTP, but codex 0.118's own /responses
    requests work against them (verified: FHL gateway, exit 0), so "responses"
    is the only wire we emit.
    """
    wire = (env.get("CODEX_WIRE_API") or "responses").strip().lower()
    if wire == "chat":
        # 过渡兼容：老配置里的 chat 静默升级为 responses（CLI 已不支持 chat）。
        return "responses"
    return wire if wire == "responses" else "responses"


def _ping_body(env: dict[str, str], wire: str) -> tuple[str, dict]:
    if wire == "chat":
        return "/chat/completions", {
            "model": env["CODEX_MODEL"],
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1,
            "stream": False,
        }
    return "/responses", {
        "model": env["CODEX_MODEL"],
        "input": [{"role": "user", "content": "ping"}],
        "stream": False,
    }


def _provider_config_args(env: dict[str, str]) -> list[str]:
    """codex -c overrides shared by execute and conclude.

    wire_api 恒为 responses（codex 0.118 删除了 chat wire；见 _wire_api）。
    env_key=OPENAI_API_KEY 让 CLI 从环境变量取 key——0.118 的自定义 provider
    不需要 ~/.codex/auth.json（实测容器内无 auth.json、exit 0）。
    """
    return [
        "-c",
        'model_provider="zorvyn"',
        "-c",
        'model_providers.zorvyn.name="zorvyn"',
        "-c",
        'model_providers.zorvyn.wire_api="responses"',
        "-c",
        'model_reasoning_effort="high"',
        "-c",
        f'model_providers.zorvyn.base_url="{env["CODEX_BASE_URL"]}"',
        "-c",
        'model_providers.zorvyn.env_key="OPENAI_API_KEY"',
    ]


class CodexDriver(RegexSessionDriver):
    type_name = "codex"

    def __init__(self, local: bool = False):
        self.local = local

    def local_binary(self) -> str | None:
        return "codex"

    def extract_session(self, session: str | None, stdout: str, stderr: str) -> str | None:
        """Thread id from `codex exec --json` stdout, falling back to stderr regex.

        In --json mode the CLI no longer prints "session id: ..." to stderr;
        the thread id arrives as the thread.started event's thread_id field.
        """
        if session:
            return session
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if (
                isinstance(event, dict)
                and event.get("type") == "thread.started"
            ):
                thread_id = event.get("thread_id")
                if isinstance(thread_id, str) and thread_id:
                    return thread_id
        return super().extract_session(session, stdout, stderr)

    def extract_response_text(self, stdout: str, stderr: str) -> str:
        """Final agent message from `codex exec --json` JSONL stdout.

        exec --json wraps everything in NDJSON events; the payload the task
        runners parse (conclude JSON etc.) lives in the last agent_message
        item. Without --json (legacy local mode) stdout is already plain text.
        """
        if not stdout.lstrip().startswith('{"'):
            return stdout
        last_message: str | None = None
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("type") != "item.completed":
                continue
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    last_message = text
        return last_message if last_message is not None else stdout

    def check_health(self, worker: WorkerConfig, *, timeout: float) -> HealthResult:
        env = worker.env
        # CODEX_LOCAL_BASE_URL lets host-side callers (dispatcher healthcheck,
        # server test endpoint) reach the model via a host-reachable alias
        # (e.g. http://127.0.0.1:3425/v1) while the container-side codex CLI
        # keeps using CODEX_BASE_URL (e.g. http://host.docker.internal:3425/v1).
        # 与 claudecode adapter 的 ANTHROPIC_LOCAL_BASE_URL 同一模式。
        base_url = env.get("CODEX_LOCAL_BASE_URL") or env["CODEX_BASE_URL"]
        headers = {
            "Authorization": f"Bearer {env['OPENAI_API_KEY']}",
            "content-type": "application/json",
        }
        proxies = proxies_from_env(env)
        path, body = _ping_body(env, "responses")
        result = http_ping(
            f"{base_url}{path}",
            headers=headers,
            json_body=body,
            timeout=timeout,
            proxies=proxies,
        )
        if result.ok:
            return result
        if result.status is None:
            # None = 网络层异常（连接拒绝/DNS/超时，requests 抛 RequestException
            # 而非返回响应）。这与网关无关，fallback 同样会死在网络上，直接判负。
            return result
        # /responses 非 2xx：部分网关（FHL 实测）不实现 Responses API 的裸
        # HTTP 形态——502 只是网关层面，codex CLI 0.118 自己的 /responses
        # 会话请求照样能通（CLI 自带重试与流式协商）。此时改探
        # /chat/completions，2xx 说明网关活着、key 有效，判健康。
        chat_path, chat_body = _ping_body(env, "chat")
        fallback = http_ping(
            f"{base_url}{chat_path}",
            headers=headers,
            json_body=chat_body,
            timeout=timeout,
            proxies=proxies,
        )
        if fallback.ok:
            return fallback
        return result  # 两者都失败：保留 /responses 的原始错误（更贴近 CLI 视角）

    def describe_health(self, worker: WorkerConfig) -> str:
        wire = _wire_api(worker.env)
        path, _ = _ping_body(worker.env, wire)
        return f"POST {worker.env['CODEX_BASE_URL']}{path} (model={worker.env['CODEX_MODEL']})"

    def build_execute(self, worker: WorkerConfig, prompt: str, session: str | None) -> DriverResult:
        if self.local:
            return DriverResult(
                argv=[
                    "codex",
                    "exec",
                    "--json",
                    "--dangerously-bypass-approvals-and-sandbox",
                    "--",
                    prompt,
                ]
            )
        env = worker.env
        return DriverResult(
            argv=[
                "codex",
                "exec",
                "--json",
                "--dangerously-bypass-approvals-and-sandbox",
                "--model",
                env["CODEX_MODEL"],
                *_provider_config_args(env),
                "--",
                prompt,
            ]
        )

    def build_conclude(self, worker: WorkerConfig, prompt: str, session: str) -> list[str]:
        if self.local:
            return [
                "codex",
                "exec",
                "resume",
                session,
                "--json",
                "--dangerously-bypass-approvals-and-sandbox",
                "--",
                prompt,
            ]
        env = worker.env
        return [
            "codex",
            "exec",
            "resume",
            session,
            "--json",
            "--dangerously-bypass-approvals-and-sandbox",
            "--model",
            env["CODEX_MODEL"],
            *_provider_config_args(env),
            "--",
            prompt,
        ]
