"""Best-effort transfer of structured worker artifacts before task cleanup."""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import shlex
import sys
import uuid

from zorvyn.dispatcher import worker_evidence

LOG = logging.getLogger(__name__)


class SolveEvidenceSession:
    def __init__(self, manager, container_name: str, client, project_id: str, worker, task_id: str, task_type: str, *, local: bool):
        token = uuid.uuid4().hex
        self.task_id = f"{task_id}-{token}"
        self.task_type = task_type
        self.manager = manager
        self.container_name = container_name
        self.client = client
        self.project_id = project_id
        self.worker = worker
        self.local = local
        self.python = sys.executable if local else "python3"
        if local:
            self.root = str(Path(container_name).resolve() / ".zorvyn-evidence" / token)
            self.helper = str(Path(self.root) / "evidence_tool.py")
        else:
            # Docker put_archive creates root-owned parents. Keep the read-only
            # helper separate so kali creates and owns its own evidence directory.
            self.root = f"/tmp/zorvyn-evidence/{token}"
            self.helper = f"/tmp/zorvyn-prompts/evidence-{token}/evidence_tool.py"
        self._uploaded_digest: str | None = None

    def deploy(self) -> None:
        self.manager.write_text_file(self.container_name, self.helper, Path(worker_evidence.__file__).read_text(encoding="utf-8"))

    def prompt(self) -> str:
        argv = [self.python, self.helper, "--work-dir", self.root]
        command = (
            "& " + " ".join("'" + arg.replace("'", "''") + "'" for arg in argv)
            if self.local and os.name == "nt" else shlex.join(argv)
        )
        return (
            "\n\n## Structured solve evidence\n"
            f"Use only this task's evidence directory: {self.root}\n"
            f"Initialize it now with: {command} init\n"
            "Record effective observed steps at reconnaissance (init), vulnerability validation (trigger), and flag retrieval (flag). "
            "Save the actual command response excerpt before the next command; do not infer output from memory or copy the live activity feed. "
            "Record the flag response BEFORE submitting a flag or reporting completion. "
            f"For each stage use: {command} step --stage init --summary 'What was confirmed and why it matters' "
            "--command 'the actual command' --output-file 'response.txt'\n"
            "response.txt must be saved inside the evidence directory (use an absolute path if your cwd differs). "
            "Use --stage trigger or --stage flag as appropriate. Terminal screenshots are rendered from this supplied excerpt; "
            "they are evidence excerpts, not desktop captures. "
            "For a browser already opened with playwright-cli, add --web and, for a named browser session, --session NAME; "
            "this screenshots the current page without navigating or opening another browser. "
            f"Before submitting a flag, copy the final actually executed exploit into {self.root}/exp.py and register it with: {command} exploit --file exp.py\n"
            "Keep the complete exploit unchanged; omit it for a manual solve. Keep only effective steps and real screenshots. "
            "Limits: 40 steps, 16000 characters per command/output, 128000 bytes for the exploit, 6 PNG screenshots (2 MiB each). "
            "Evidence/screenshot failures are optional and must not interrupt solving. Do not change the required final JSON format.\n"
        )

    def collect(self) -> None:
        try:
            process = self.manager.build_exec_process(
                self.container_name, dict(self.worker.env),
                [self.python, self.helper, "--work-dir", self.root, "collect"],
                timeout_seconds=10,
            )
            process.start()
            result = process.communicate(timeout=15)
            if result.returncode != 0 or not result.stdout.strip():
                return
            if len(result.stdout.encode("utf-8")) > worker_evidence.MAX_TRANSFER_BYTES:
                LOG.warning("worker evidence payload exceeds transfer limit project=%s", self.project_id)
                return
            evidence = json.loads(result.stdout)
            if not isinstance(evidence, dict) or not any(evidence.get(key) for key in ("steps", "exploit_code", "flag_output", "screenshots")):
                return
            payload = {key: evidence.get(key, [] if key in ("steps", "screenshots") else "") for key in ("steps", "exploit_code", "flag_output", "screenshots")}
            payload.update(task_id=self.task_id, task_type=self.task_type, worker=self.worker.name)
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            if digest == self._uploaded_digest:
                return
            response = self.client.upload_solve_evidence(self.project_id, payload)
            if response.ok:
                self._uploaded_digest = digest
            else:
                LOG.warning("solve evidence upload failed project=%s status=%s", self.project_id, response.status_code)
        except Exception as exc:
            LOG.warning("solve evidence collection skipped project=%s task=%s: %s", self.project_id, self.task_id, exc)


def prepare_solve_evidence(config, manager, container_name: str, client, project_id: str, worker, task_id: str, task_type: str) -> SolveEvidenceSession | None:
    if worker.type == "mock":
        return None
    try:
        session = SolveEvidenceSession(manager, container_name, client, project_id, worker, task_id, task_type, local=config.runtime.execution == "local")
        session.deploy()
        return session
    except Exception as exc:
        LOG.warning("solve evidence setup skipped project=%s task=%s: %s", project_id, task_id, exc)
        return None
