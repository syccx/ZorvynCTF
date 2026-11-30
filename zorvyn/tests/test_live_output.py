from __future__ import annotations

import json

from zorvyn.dispatcher.protocol.client import ApiResult
from zorvyn.dispatcher.runtime.live_output import LiveOutputReporter
from zorvyn.dispatcher.workers.adapters.claudecode import ClaudeCodeDriver


class RecordingClient:
    def __init__(self) -> None:
        self.posted: list[tuple[str, dict, str | None]] = []

    def post_event(self, kind: str, payload: dict, project_id=None, challenge_id=None) -> ApiResult:
        self.posted.append((kind, payload, project_id))
        return ApiResult(201, {})


def _assistant_message(text: str) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": text}]},
        },
        ensure_ascii=False,
    )


def _tool_message(name: str, payload: dict) -> str:
    return json.dumps(
        {
            "type": "assistant",
            "message": {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": payload}]},
        },
        ensure_ascii=False,
    )


def test_reporter_streams_ndjson_across_split_chunks() -> None:
    client = RecordingClient()
    reporter = LiveOutputReporter(client, "proj_001", "explore", "智谱")
    # Chunks deliberately split mid-line to exercise the line buffer.
    raw = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init", "model": "glm-4.7"}),
            _assistant_message("先看首页源码"),
            _tool_message("Bash", {"command": "curl -s http://target/ | head"}),
            json.dumps({"type": "result", "result": "flag{found}"}),
        ]
    )
    reporter.feed(raw[:40])
    reporter.feed(raw[40:100])
    reporter.feed(raw[100:])
    reporter.flush()  # 最后一行没有换行符，flush 兜底

    kinds = [(payload["type"], payload["text"]) for _, payload, _ in client.posted]
    assert kinds[0] == ("system", "会话启动 model=glm-4.7")
    assert ("assistant", "先看首页源码") in kinds
    assert any(t == "tool" and text.startswith("Bash → curl") for t, text in kinds)
    assert kinds[-1] == ("result", "flag{found}")
    assert all(kind == "task.output" for kind, _, _ in client.posted)
    assert all(project_id == "proj_001" for _, _, project_id in client.posted)
    assert all(payload["task"] == "explore" for _, payload, _ in client.posted)
    assert all(payload["worker"] == "智谱" for _, payload, _ in client.posted)


def test_reporter_dedupes_repeated_lines_and_caps_volume() -> None:
    client = RecordingClient()
    reporter = LiveOutputReporter(client, "proj_001", "reason", "", clock=lambda: 0.0)
    line = _assistant_message("同一段输出")
    for _ in range(5):
        reporter.feed(line + "\n")
    assert len(client.posted) == 1

    cap_reporter = LiveOutputReporter(client, "proj_001", "reason", "", clock=lambda: 0.0)
    for index in range(500):
        cap_reporter.feed(_assistant_message(f"msg-{index}") + "\n")
    assert cap_reporter._posted == 400  # MAX_EVENTS_PER_TASK


def test_driver_argv_streams_json_and_extract_parses_result() -> None:
    driver = ClaudeCodeDriver()
    result = driver.build_execute(
        _claude_worker(), "prompt text", session="11111111-1111-1111-1111-111111111111"
    )
    assert "--output-format" in result.argv
    assert result.argv[result.argv.index("--output-format") + 1] == "stream-json"
    assert "--verbose" in result.argv
    conclude = driver.build_conclude(_claude_worker(), "prompt", "s")
    assert "stream-json" in conclude

    stdout = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init"}),
            _assistant_message("partial answer"),
            json.dumps({"type": "result", "result": "final json answer"}),
            "",
        ]
    )
    assert driver.extract_response_text(stdout, "") == "final json answer"

    # No result line -> last assistant text wins.
    stdout_only_assistant = _assistant_message("assistant fallback") + "\n"
    assert driver.extract_response_text(stdout_only_assistant, "") == "assistant fallback"

    # Plain text stdout (non-stream output) passes through untouched.
    assert driver.extract_response_text("plain text", "") == "plain text"


def _claude_worker() -> object:
    from zorvyn.dispatcher.config import WorkerConfig

    return WorkerConfig(
        name="智谱",
        type="claudecode",
        task_types=["bootstrap", "reason", "explore"],
        max_running=1,
        priority=0,
        env={
            "ANTHROPIC_BASE_URL": "https://open.bigmodel.cn/api/paas/v4",
            "ANTHROPIC_AUTH_TOKEN": "sk-test",
            "ANTHROPIC_MODEL": "glm-4.7",
        },
    )


def test_reporter_samples_usage_from_result_message() -> None:
    client = RecordingClient()
    reporter = LiveOutputReporter(client, "proj_002", "explore", "glm")
    reporter.feed(
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "result": "done",
                "usage": {
                    "input_tokens": 1200,
                    "output_tokens": 340,
                    "cache_read_input_tokens": 5000,
                    "cache_creation_input_tokens": 60,
                },
                "total_cost_usd": 0.123456,
            }
        )
    )
    reporter.flush()
    usage_events = [(kind, payload) for kind, payload, _ in client.posted if kind == "task.usage"]
    assert len(usage_events) == 1
    kind, payload = usage_events[0]
    assert payload["input_tokens"] == 1200
    assert payload["output_tokens"] == 340
    assert payload["cache_read_tokens"] == 5000
    assert payload["cache_creation_tokens"] == 60
    assert payload["cost_usd"] == 0.1235
    assert payload["task"] == "explore"


def test_reporter_skips_result_without_usage_or_zero_counters() -> None:
    client = RecordingClient()
    reporter = LiveOutputReporter(client, "proj_003", "reason", "glm")
    reporter.feed(json.dumps({"type": "result", "subtype": "success", "result": "ok"}))
    reporter.feed(
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "result": "ok",
                "usage": {"input_tokens": 0, "output_tokens": 0},
            }
        )
    )
    reporter.flush()
    assert all(kind != "task.usage" for kind, _, _ in client.posted)
