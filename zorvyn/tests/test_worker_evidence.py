from __future__ import annotations

import base64
import importlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from zorvyn.dispatcher.protocol.client import ApiResult, ZorvynClient
from zorvyn.dispatcher.runtime.cancellation import TaskCancellation
from zorvyn.dispatcher.runtime.process import ProcessResult
from zorvyn.dispatcher.tasks import bootstrap, explore
from conftest import FakeClient, FakeContainerManager, FakeDriver, FakeLease, make_config, make_intent, make_project


def _helper():
    name = "zorvyn.dispatcher.worker_evidence"
    assert importlib.util.find_spec(name) is not None, "Worker evidence recorder is missing"
    return importlib.import_module(name)


def test_recorder_retains_effective_steps_actual_exp_and_flag_output(tmp_path, monkeypatch):
    helper = _helper()
    monkeypatch.setattr(helper.shutil, "which", lambda _name: None)
    recorder = helper.EvidenceRecorder(tmp_path)
    code = "import requests\nprint(requests.get('http://challenge/').text)\n"
    (tmp_path / "exp.py").write_bytes(code.encode("utf-8"))
    recorder.record_step("init", "Inspect challenge", "file attachment", "ELF 64-bit")
    recorder.record_step("flag", "Read flag", "python3 exp.py", "answer: flag{real}\n")
    recorder.set_exploit("exp.py")

    result = recorder.collect()
    assert result["steps"] == [
        {"stage": "init", "summary": "Inspect challenge", "command": "file attachment", "output": "ELF 64-bit"},
        {"stage": "flag", "summary": "Read flag", "command": "python3 exp.py", "output": "answer: flag{real}\n"},
    ]
    assert result["exploit_code"] == code
    assert result["flag_output"] == "answer: flag{real}\n"
    assert result["screenshots"] == []


def test_collector_only_reads_explicit_regular_files_inside_task_directory(tmp_path):
    helper = _helper()
    task = tmp_path / "task"
    task.mkdir()
    (tmp_path / "secret.py").write_text("unrelated container file", encoding="utf-8")
    recorder = helper.EvidenceRecorder(task)
    with pytest.raises(ValueError):
        recorder.set_exploit("../secret.py")
    (task / "evidence.json").write_text(json.dumps({
        "steps": [], "exploit_path": "../secret.py", "flag_output": "",
        "screenshots": [{"filename": "../secret.py", "caption": "escape", "stage": "init"}],
    }), encoding="utf-8")
    assert recorder.collect() == {"steps": [], "exploit_code": "", "flag_output": "", "screenshots": []}


def test_collector_omits_oversized_code_instead_of_truncating_a_runnable_exp(tmp_path):
    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)
    (tmp_path / "exp.py").write_bytes(b"x" * (helper.MAX_EXP_BYTES + 1))
    with pytest.raises(ValueError):
        recorder.set_exploit("exp.py")
    assert recorder.collect()["exploit_code"] == ""


def test_many_large_effective_steps_preserve_latest_flag_within_manifest_budget(tmp_path, monkeypatch):
    helper = _helper()
    monkeypatch.setattr(helper.shutil, "which", lambda _name: None)
    recorder = helper.EvidenceRecorder(tmp_path)
    for _ in range(helper.MAX_STEPS - 1):
        recorder.record_step("trigger", "Observed response", "x" * 16_000, "y" * 16_000)
    recorder.record_step("flag", "Final response", "python exp.py", "flag{last}")
    result = recorder.collect()
    assert result["flag_output"] == "flag{last}"
    assert result["steps"][-1]["stage"] == "flag"
    assert (tmp_path / "evidence.json").stat().st_size <= helper.MAX_MANIFEST_BYTES


def test_capture_web_uses_existing_playwright_cli_session_and_registers_real_image(tmp_path, monkeypatch):
    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)
    calls = []
    png = b"\x89PNG\r\n\x1a\n" + b"test image"

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--filename="))).write_bytes(png)

    monkeypatch.setattr(helper.subprocess, "run", run)
    result = recorder.capture_web("trigger", "Validated response", session="challenge-session")
    assert result is not None
    assert calls[0][0][:3] == ["playwright-cli", "-s=challenge-session", "screenshot"]
    assert calls[0][1]["timeout"] <= 15
    record = recorder.collect()["screenshots"][0]
    assert record["stage"] == "trigger"
    assert record["caption"] == "Validated response"
    assert base64.b64decode(record["content_base64"]) == png


def test_screenshot_failure_keeps_structured_evidence(tmp_path, monkeypatch):
    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)
    monkeypatch.setattr(helper.shutil, "which", lambda _name: "freeze")

    def fail(*_args, **_kwargs):
        raise OSError("missing renderer")

    monkeypatch.setattr(helper.subprocess, "run", fail)
    recorder.record_step("trigger", "Confirmed response", "curl target", "observed response")
    assert len(recorder.collect()["steps"]) == 1
    assert recorder.collect()["screenshots"] == []


def test_real_collector_payload_matches_server_contract_with_long_screenshot_caption(tmp_path, monkeypatch):
    from zorvyn.server.solve_evidence import SolveEvidenceInput

    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)

    def run(argv, **_kwargs):
        Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--filename="))).write_bytes(b"\x89PNG\r\n\x1a\nimage")

    monkeypatch.setattr(helper.subprocess, "run", run)
    recorder.capture_web("flag", "Detailed observation " * 200)
    result = recorder.collect()
    validated = SolveEvidenceInput.model_validate({"task_id": "task-1", "task_type": "explore", "worker": "worker", **result})
    assert len(validated.screenshots) == 1
    assert len(validated.screenshots[0].caption) == 1000


def test_screenshot_count_limit_stops_rendering_more_images(tmp_path, monkeypatch):
    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)
    calls = []

    def run(argv, **_kwargs):
        calls.append(argv)
        Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--filename="))).write_bytes(b"\x89PNG\r\n\x1a\nimage")

    monkeypatch.setattr(helper.subprocess, "run", run)
    for _ in range(helper.MAX_SCREENSHOTS + 2):
        recorder.capture_web("trigger", "Observed response")
    assert len(calls) == helper.MAX_SCREENSHOTS
    assert len(list((tmp_path / "assets").glob("*.png"))) == helper.MAX_SCREENSHOTS


def test_oversized_capture_is_removed_from_task_assets(tmp_path, monkeypatch):
    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)

    def run(argv, **_kwargs):
        Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--filename="))).write_bytes(b"x" * (helper.MAX_IMAGE_BYTES + 1))

    monkeypatch.setattr(helper.subprocess, "run", run)
    assert recorder.capture_web("init", "Large response") is None
    assert list((tmp_path / "assets").glob("*.png")) == []


def test_cli_transfers_large_unicode_context_with_four_images_as_utf8(tmp_path, monkeypatch):
    helper = _helper()
    recorder = helper.EvidenceRecorder(tmp_path)
    for index in range(8):
        recorder.record_step("flag" if index == 7 else "trigger", "中" * 4000, "中" * 16000, "中" * 16000, screenshot=False)
    code = "#" + "中" * 42666
    (tmp_path / "exp.py").write_bytes(code.encode("utf-8"))
    recorder.set_exploit("exp.py")

    def run(argv, **_kwargs):
        Path(next(arg.split("=", 1)[1] for arg in argv if arg.startswith("--filename="))).write_bytes(b"\x89PNG\r\n\x1a\n" + b"x" * (helper.MAX_IMAGE_BYTES - 8))

    with monkeypatch.context() as scoped:
        scoped.setattr(helper.subprocess, "run", run)
        for _ in range(4):
            recorder.capture_web("trigger", "实际响应")
    tool = tmp_path / "evidence_tool.py"
    tool.write_bytes(Path(helper.__file__).read_bytes())
    result = subprocess.run([sys.executable, str(tool), "--work-dir", str(tmp_path), "collect"], capture_output=True, timeout=10)
    assert result.returncode == 0
    assert len(result.stdout) < 13_000_000
    data = json.loads(result.stdout.decode("utf-8"))
    assert len(data["screenshots"]) == 4
    assert data["exploit_code"] == code
    assert data["flag_output"] == "中" * 16000


def test_transfer_budget_discards_images_while_preserving_text_and_exp():
    helper = _helper()
    assert hasattr(helper, "encode_evidence"), "Bounded evidence serialization is missing"
    evidence = {"steps": [{"stage": "flag", "summary": "Read flag"}], "exploit_code": "print('flag{real}')", "flag_output": "flag{real}", "screenshots": [{"content_base64": "x" * 4000}]}
    payload = helper.encode_evidence(evidence, max_bytes=1000)
    result = json.loads(payload)
    assert result["screenshots"] == []
    assert result["exploit_code"] == evidence["exploit_code"]
    assert result["flag_output"] == evidence["flag_output"]


def test_atomic_write_does_not_use_a_preexisting_nonregular_fixed_temp_path(tmp_path):
    helper = _helper()
    (tmp_path / "evidence.tmp").mkdir()
    recorder = helper.EvidenceRecorder(tmp_path)
    recorder.record_step("init", "Observed response", "file attachment", "ELF", screenshot=False)
    assert len(recorder.collect()["steps"]) == 1


def test_protocol_posts_evidence_as_json(monkeypatch):
    client = ZorvynClient("http://localhost")
    calls = []
    monkeypatch.setattr(client, "_request_json", lambda *a, **kw: calls.append((a, kw)) or ApiResult(201))
    payload = {"task_id": "task-1", "task_type": "explore", "worker": "worker", "steps": [], "exploit_code": "", "flag_output": "", "screenshots": []}
    assert hasattr(client, "upload_solve_evidence"), "Evidence upload endpoint is missing"
    assert client.upload_solve_evidence("project", payload).ok
    assert calls == [(("POST", "/projects/project/solve-evidence"), {"json": payload})]


@pytest.mark.skipif(os.name != "nt", reason="PowerShell command syntax")
def test_local_windows_prompt_uses_powershell_call_operator(tmp_path):
    _helper()
    from zorvyn.dispatcher.solve_evidence import SolveEvidenceSession

    config = make_config()
    session = SolveEvidenceSession(FakeContainerManager(), str(tmp_path), FakeClient(make_project()), "project", config.workers[0], "intent", "explore", local=True)
    assert "Initialize it now with: & '" in session.prompt()


@pytest.mark.parametrize("task_type", ["bootstrap", "explore"])
def test_worker_uploads_evidence_before_conclude_and_survives_upload_failure(task_type, tmp_path, monkeypatch):
    _helper()
    config = make_config()
    config.workers[0].type = "codex"
    config.runtime.worker_healthcheck = "off"
    intent = make_intent()
    project = make_project(intents=[intent])
    events = []

    class Client(FakeClient):
        def upload_solve_evidence(self, project_id, payload):
            events.append(("upload", project_id, payload))
            raise OSError("server temporarily unavailable")

        def conclude(self, *args):
            events.append(("conclude",))
            return super().conclude(*args)

    class Containers(FakeContainerManager):
        def build_exec_process(self, *_args, **_kwargs):
            class Process:
                def start(self):
                    pass

                def communicate(self, **_kwargs):
                    return ProcessResult(0, json.dumps({"steps": [{"stage": "flag", "summary": "Read flag", "command": "python exp.py", "output": "flag{real}"}], "exploit_code": "print('flag{real}')", "flag_output": "flag{real}", "screenshots": []}), "")
            return Process()

    client = Client(project)
    containers = Containers()
    driver = FakeDriver()
    lease = FakeLease()
    task = bootstrap if task_type == "bootstrap" else explore
    monkeypatch.setattr(task, "get_driver", lambda *_a, **_kw: driver)
    monkeypatch.setattr(task.HeartbeatLease, "for_intent", lambda *_a, **_kw: lease)
    result = ProcessResult(0, '{"accepted":true,"data":{"description":"confirmed","fact":{"description":"solved"},"complete":{"description":"goal met"}}}', "")
    monkeypatch.setattr(task, "run_worker_process" if task_type == "bootstrap" else "_run_process", lambda *_a, **_kw: result)
    args = (config, client, containers, project)
    outcome = task.run_bootstrap_task(*args, intent, config.workers[0], TaskCancellation()) if task_type == "bootstrap" else task.run_explore_task(*args, "facts: []", intent, config.workers[0], TaskCancellation())

    assert outcome == "success"
    assert [event[0] for event in events][:2] == ["upload", "conclude"]
    evidence = events[0][2]
    assert evidence["task_type"] == task_type
    assert evidence["worker"] == config.workers[0].name
    assert evidence["exploit_code"] == "print('flag{real}')"
    assert "flag{real}" in evidence["flag_output"]
    assert "init" in driver.execute_prompts[0] and "trigger" in driver.execute_prompts[0]
    assert "evidence_tool.py" in driver.execute_prompts[0]
