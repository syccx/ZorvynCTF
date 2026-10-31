from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable

from cairn.dispatcher.protocol.client import CairnClient

LOG = logging.getLogger(__name__)

# 单条输出事件文本上限（避免一条工具结果撑爆 UI 与数据库）。
MAX_TEXT_CHARS = 2000
# 单个任务最多上报的输出事件数，超限后静默丢弃，防止失控刷库。
MAX_EVENTS_PER_TASK = 400
# 非法 JSON 行的原始文本兜底上报的最小间隔（秒），防止纯文本输出刷屏。
RAW_LINE_THROTTLE_SECONDS = 2.0


def _compact(value: object, limit: int = MAX_TEXT_CHARS) -> str:
    """Human-readable one-line rendering of arbitrary JSON-ish values."""
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(value)
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _tool_brief(name: str, payload: dict) -> str:
    """Compact per-tool summary of a tool_use input block."""
    for key in ("command", "cmd", "prompt", "file_path", "path", "url", "pattern", "query"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return _compact(value, 300)
    return _compact(payload, 300)


class LiveOutputReporter:
    """Streams ``claude --output-format stream-json`` stdout to the server as events.

    Chunks arrive from the exec reader thread; complete NDJSON lines are parsed and
    each meaningful message is posted best-effort as a ``task.output`` event so the
    UI can show the agent thinking/tooling in real time. Never raises: any parse or
    network failure is swallowed (this is observability, not control flow).
    """

    def __init__(
        self,
        client: CairnClient,
        project_id: str,
        task_type: str,
        worker_name: str = "",
        *,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._client = client
        self._project_id = project_id
        self._task_type = task_type
        self._worker_name = worker_name
        self._clock = clock
        self._buffer = ""
        self._posted = 0
        self._last_raw_at = clock()
        self._last_signature: tuple | None = None

    def feed(self, chunk: str) -> None:
        self._buffer += chunk
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._handle_line(line.strip())

    def flush(self) -> None:
        """Process a trailing line left in the buffer (stream ended without newline)."""
        if self._buffer:
            line, self._buffer = self._buffer, ""
            self._handle_line(line.strip())

    def _handle_line(self, line: str) -> None:
        if not line:
            return
        try:
            message = json.loads(line)
        except ValueError:
            # Non-JSON stdout (CLI banners, warnings): throttle raw passthrough.
            now = self._clock()
            if now - self._last_raw_at >= RAW_LINE_THROTTLE_SECONDS:
                self._last_raw_at = now
                self._emit("system", _compact(line, 300))
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "assistant":
            self._handle_assistant(message)
        elif kind == "system":
            subtype = message.get("subtype", "")
            model = (message.get("model") or "") if subtype == "init" else ""
            text = f"会话启动 model={model}" if model else f"system/{subtype}"
            self._emit("system", _compact(text, 200))
        elif kind == "result":
            text = message.get("result")
            if isinstance(text, str) and text.strip():
                self._emit("result", _compact(text, MAX_TEXT_CHARS))
            self._emit_usage(message)

    def _emit_usage(self, message: dict) -> None:
        """claude CLI 的 result 消息带 usage/total_cost_usd——采样成 task.usage 事件供统计。"""
        usage = message.get("usage")
        if not isinstance(usage, dict):
            return

        def _int(key: str) -> int:
            value = usage.get(key)
            return value if isinstance(value, int) else 0

        cost = message.get("total_cost_usd")
        payload = {
            "task": self._task_type,
            "worker": self._worker_name,
            "input_tokens": _int("input_tokens"),
            "output_tokens": _int("output_tokens"),
            "cache_read_tokens": _int("cache_read_input_tokens"),
            "cache_creation_tokens": _int("cache_creation_input_tokens"),
            "cost_usd": round(cost, 4) if isinstance(cost, (int, float)) else None,
        }
        counted = (
            payload["input_tokens"],
            payload["output_tokens"],
            payload["cache_read_tokens"],
            payload["cache_creation_tokens"],
        )
        if not any(counted) and payload["cost_usd"] is None:
            return
        try:
            self._client.post_event("task.usage", payload, project_id=self._project_id)
        except Exception as exc:  # 统计丢失无关紧要
            LOG.debug("task.usage post failed project=%s error=%s", self._project_id, exc)

    def _handle_assistant(self, message: dict) -> None:
        nested = message.get("message")
        if not isinstance(nested, dict):
            return
        content = nested.get("content")
        if isinstance(content, str):
            self._emit("assistant", _compact(content))
            return
        if not isinstance(content, list):
            return
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "text":
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    self._emit("assistant", _compact(text))
            elif block_type == "tool_use":
                name = str(block.get("name") or "tool")
                payload = block.get("input")
                brief = _tool_brief(name, payload if isinstance(payload, dict) else {})
                self._emit("tool", f"{name} → {brief}")
            # thinking 块内容也透出（加密思考流在 API 侧通常不可见，有则显示）。
            elif block_type == "thinking":
                text = block.get("thinking") or block.get("text")
                if isinstance(text, str) and text.strip():
                    self._emit("thinking", _compact(text))

    def _emit(self, out_type: str, text: str) -> None:
        if not text:
            return
        if self._posted >= MAX_EVENTS_PER_TASK:
            return
        # 去重：CLI 偶发重复行（重试/重绘），连续相同内容只报一次。
        signature = (out_type, text)
        if signature == self._last_signature:
            return
        self._last_signature = signature
        self._posted += 1
        try:
            self._client.post_event(
                "task.output",
                {
                    "task": self._task_type,
                    "type": out_type,
                    "text": text,
                    "worker": self._worker_name,
                },
                project_id=self._project_id,
            )
        except Exception as exc:  # 上报失败绝不影响任务执行
            LOG.debug("task.output post failed project=%s error=%s", self._project_id, exc)
