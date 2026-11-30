from __future__ import annotations

import json

from zorvyn.dispatcher.config import WorkerConfig
from zorvyn.dispatcher.workers.base import DriverResult, SeedSessionDriver
from zorvyn.dispatcher.workers.health import HealthResult, http_ping, proxies_from_env


ANTHROPIC_VERSION = "2023-06-01"

# stream-json 让 claude 每条助手消息/工具调用完成即输出一行 NDJSON，
# dispatcher 据此实时上报 task.output 事件（-p 模式下 stream-json 需要 --verbose）。
STREAM_FLAGS = ["--verbose", "--output-format", "stream-json"]


class ClaudeCodeDriver(SeedSessionDriver):
    type_name = "claudecode"

    def local_binary(self) -> str | None:
        return "claude"

    def check_health(self, worker: WorkerConfig, *, timeout: float) -> HealthResult:
        env = worker.env
        # ANTHROPIC_LOCAL_BASE_URL lets host-side callers (dispatcher healthcheck,
        # server writeup/test endpoints) reach the model via a host-reachable
        # alias (e.g. http://127.0.0.1:11434) while the container-side agent CLI
        # keeps using ANTHROPIC_BASE_URL (e.g. http://host.docker.internal:11434).
        base_url = env.get("ANTHROPIC_LOCAL_BASE_URL") or env["ANTHROPIC_BASE_URL"]
        return http_ping(
            f"{base_url}/v1/messages",
            headers={
                "Authorization": f"Bearer {env['ANTHROPIC_AUTH_TOKEN']}",
                "anthropic-version": ANTHROPIC_VERSION,
                "content-type": "application/json",
            },
            json_body={
                "model": env["ANTHROPIC_MODEL"],
                "max_tokens": 10,
                "messages": [{"role": "user", "content": "ping"}],
            },
            timeout=timeout,
            proxies=proxies_from_env(env),
        )

    def describe_health(self, worker: WorkerConfig) -> str:
        return f"POST {worker.env['ANTHROPIC_BASE_URL']}/v1/messages (model={worker.env['ANTHROPIC_MODEL']})"

    def build_execute(self, worker: WorkerConfig, prompt: str, session: str | None) -> DriverResult:
        assert session is not None
        return DriverResult(
            argv=[
                "claude",
                "--session-id",
                session,
                "--dangerously-skip-permissions",
                *STREAM_FLAGS,
                "-p",
                "--",
                prompt,
            ],
            session=session,
        )

    def build_conclude(self, worker: WorkerConfig, prompt: str, session: str) -> list[str]:
        return [
            "claude",
            "-r",
            session,
            "--dangerously-skip-permissions",
            *STREAM_FLAGS,
            "-p",
            "--",
            prompt,
        ]

    def extract_response_text(self, stdout: str, stderr: str) -> str:
        """Parse stream-json NDJSON back to the final answer text.

        Prefers the ``result`` message's ``result`` field; falls back to the last
        assistant text block; falls back to raw stdout (e.g. plain text output).
        """
        result_text: str | None = None
        assistant_text: str | None = None
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            if message.get("type") == "result" and isinstance(message.get("result"), str):
                result_text = message["result"]
            elif message.get("type") == "assistant":
                nested = message.get("message")
                if isinstance(nested, dict):
                    content = nested.get("content")
                    if isinstance(content, list):
                        for block in content:
                            if isinstance(block, dict) and block.get("type") == "text":
                                text = block.get("text")
                                if isinstance(text, str) and text.strip():
                                    assistant_text = text
        if result_text is not None:
            return result_text
        if assistant_text is not None:
            return assistant_text
        return stdout
