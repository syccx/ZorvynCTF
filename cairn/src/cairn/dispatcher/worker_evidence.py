"""Dependency-free evidence tool, copied into each solving worker at dispatch time.

Only explicitly registered files under one task directory are read. This is not a
transcript collector: terminal output must be supplied by the solving agent.
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

LOG = logging.getLogger(__name__)
MAX_EXP_BYTES = 128_000
MAX_OUTPUT_CHARS = 16_000
MAX_STEPS = 40
MAX_MANIFEST_BYTES = 1_000_000
MAX_SCREENSHOTS = 6
MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TRANSFER_BYTES = 13_000_000
STAGES = ("init", "trigger", "flag")


class EvidenceRecorder:
    def __init__(self, work_dir: str | Path):
        directory = Path(work_dir).absolute()
        if any(path.is_symlink() for path in (directory, *directory.parents)):
            raise ValueError("task evidence directory must not be a symlink")
        self.root = directory.resolve()
        self.manifest = self.root / "evidence.json"

    def _path(self, path: str | Path) -> Path:
        candidate = Path(path)
        if ".." in candidate.parts:
            raise ValueError("evidence path escapes task directory")
        target = candidate if candidate.is_absolute() else self.root / candidate
        relative = target.relative_to(self.root)
        current = self.root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("evidence symlinks are not allowed")
        return target

    def _read(self, path: str | Path, limit: int) -> bytes:
        target = self._path(path)
        metadata = target.stat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > limit:
            raise ValueError("evidence file is not a bounded regular file")
        with target.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("evidence file exceeds size limit")
        return data

    def _load(self) -> dict:
        if not self.manifest.exists():
            return {"steps": [], "exploit_path": "", "flag_output": "", "screenshots": []}
        result = json.loads(self._read("evidence.json", MAX_MANIFEST_BYTES).decode("utf-8"))
        if not isinstance(result, dict):
            raise ValueError("invalid evidence manifest")
        return result

    def _save(self, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        # Keep the newest observations, especially flag retrieval, when several
        # long effective responses exhaust the manifest budget.
        while len(payload) > MAX_MANIFEST_BYTES and len(data.get("steps", [])) > 1:
            data["steps"].pop(0)
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if len(payload) > MAX_MANIFEST_BYTES:
            raise ValueError("evidence manifest exceeds size limit")
        self._atomic_write("evidence.json", payload)
        self._atomic_write(
            "screenshots.json",
            json.dumps(data.get("screenshots", []), ensure_ascii=False, indent=2).encode("utf-8"),
        )

    def _atomic_write(self, filename: str, payload: bytes) -> None:
        target = self._path(filename)
        if target.exists() and not stat.S_ISREG(target.stat().st_mode):
            raise ValueError("evidence destination must be a regular file")
        # An exclusive random temporary file avoids following pre-existing FIFOs,
        # devices or symlinks at predictable scratch filenames.
        with tempfile.NamedTemporaryFile(prefix=".evidence-", dir=self.root, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(payload)
            except Exception:
                stream.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    def record_step(self, stage: str, summary: str, command: str, output: str, *, screenshot: bool = True) -> None:
        if stage not in STAGES:
            raise ValueError("invalid evidence stage")
        data = self._load()
        steps = data.setdefault("steps", [])
        steps.append({
            "stage": stage,
            "summary": summary[:4000],
            "command": command[:MAX_OUTPUT_CHARS],
            "output": output[:MAX_OUTPUT_CHARS],
        })
        data["steps"] = steps[-MAX_STEPS:]
        if stage == "flag":
            data["flag_output"] = output[:32_000]
        self._save(data)
        if screenshot:
            self.capture_terminal(stage, summary, command, output)

    def set_exploit(self, path: str) -> None:
        self._read(path, MAX_EXP_BYTES).decode("utf-8")
        data = self._load()
        data["exploit_path"] = str(self._path(path).relative_to(self.root))
        self._save(data)

    def _image_path(self, stage: str) -> Path:
        if stage not in STAGES:
            raise ValueError("invalid evidence stage")
        if len(self._load().get("screenshots", [])) >= MAX_SCREENSHOTS:
            raise ValueError("screenshot limit reached")
        directory = self._path("assets")
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"{stage}_{uuid.uuid4().hex[:12]}.png"

    def _register(self, path: Path, stage: str, caption: str) -> str:
        data = self._load()
        images = data.setdefault("screenshots", [])
        self._read(path, MAX_IMAGE_BYTES)
        if len(images) >= MAX_SCREENSHOTS:
            raise ValueError("screenshot limit reached")
        relative = str(path.relative_to(self.root)).replace("\\", "/")
        images.append({"filename": path.name, "path": relative, "caption": caption[:1000], "stage": stage})
        self._save(data)
        return relative

    def capture_terminal(self, stage: str, caption: str, command: str, output: str) -> str | None:
        path = None
        try:
            if shutil.which("freeze") is None:
                return None
            path = self._image_path(stage)
            lines = output[:32_000].splitlines()
            if len(lines) > 35:
                lines = lines[:17] + ["... (output excerpt) ..."] + lines[-17:]
            excerpt = "$ " + command[:2000] + "\n" + "\n".join(line[:300] for line in lines)
            subprocess.run(
                [
                    "freeze", "--window", "--theme", "dracula",
                    "--font.family", "WenQuanYi Zen Hei", "--font.size", "14",
                    "--width", "960", "--output", str(path),
                ],
                input=excerpt.encode("utf-8"), stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, check=True, timeout=15,
            )
            return self._register(path, stage, caption)
        except Exception as exc:
            self._discard_capture(path)
            LOG.warning("terminal evidence screenshot skipped: %s", exc)
            return None

    def capture_web(self, stage: str, caption: str, *, session: str | None = None) -> str | None:
        path = None
        try:
            path = self._image_path(stage)
            argv = ["playwright-cli"]
            if session:
                argv.append(f"-s={session}")
            argv.extend(["screenshot", f"--filename={path}"])
            subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=15)
            return self._register(path, stage, caption)
        except Exception as exc:
            self._discard_capture(path)
            LOG.warning("web evidence screenshot skipped: %s", exc)
            return None

    def _discard_capture(self, path: Path | None) -> None:
        if path is None:
            return
        try:
            self._path(path).unlink(missing_ok=True)
        except (OSError, ValueError):
            LOG.warning("unable to remove failed evidence capture")

    def collect(self) -> dict:
        data = self._load()
        result = {"steps": [], "exploit_code": "", "flag_output": "", "screenshots": []}
        for step in data.get("steps", [])[:MAX_STEPS]:
            if not isinstance(step, dict) or step.get("stage") not in STAGES or not isinstance(step.get("summary"), str):
                continue
            result["steps"].append({
                "stage": step["stage"], "summary": step["summary"][:4000],
                "command": str(step.get("command", ""))[:MAX_OUTPUT_CHARS],
                "output": str(step.get("output", ""))[:MAX_OUTPUT_CHARS],
            })
        result["flag_output"] = str(data.get("flag_output", ""))[:32_000]
        if data.get("exploit_path"):
            try:
                result["exploit_code"] = self._read(data["exploit_path"], MAX_EXP_BYTES).decode("utf-8")
            except (OSError, ValueError):
                LOG.warning("exploit file unavailable or outside task evidence directory")
        total = 0
        for record in data.get("screenshots", [])[:MAX_SCREENSHOTS]:
            try:
                filename = record.get("filename", "")
                if not re.fullmatch(r"[a-zA-Z0-9_-]+\.png", filename) or record.get("stage") not in STAGES:
                    continue
                payload = self._read(f"assets/{filename}", MAX_IMAGE_BYTES)
                if not payload.startswith(b"\x89PNG\r\n\x1a\n") or total + len(payload) > MAX_TOTAL_IMAGE_BYTES:
                    continue
                result["screenshots"].append({
                    "filename": filename,
                    "caption": str(record.get("caption", ""))[:1000],
                    "stage": record["stage"],
                    "content_base64": base64.b64encode(payload).decode("ascii"),
                })
                total += len(payload)
            except (OSError, ValueError, TypeError, AttributeError):
                LOG.warning("invalid evidence screenshot skipped")
        return result


def encode_evidence(evidence: dict, *, max_bytes: int = MAX_TRANSFER_BYTES) -> bytes:
    """Keep text/EXP intact and shed images if the serialized transfer is too large."""
    bounded = {**evidence, "screenshots": list(evidence.get("screenshots", []))}
    payload = json.dumps(bounded, ensure_ascii=False).encode("utf-8")
    while len(payload) + 1 > max_bytes and bounded["screenshots"]:
        bounded["screenshots"].pop()
        payload = json.dumps(bounded, ensure_ascii=False).encode("utf-8")
    if len(payload) + 1 > max_bytes:
        raise ValueError("structured evidence exceeds transfer budget")
    return payload + b"\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", required=True)
    subparsers = parser.add_subparsers(dest="action", required=True)
    subparsers.add_parser("init")
    subparsers.add_parser("collect")
    step = subparsers.add_parser("step")
    step.add_argument("--stage", choices=STAGES, required=True)
    step.add_argument("--summary", required=True)
    step.add_argument("--command", default="")
    step.add_argument("--output", default="")
    step.add_argument("--output-file")
    step.add_argument("--web", action="store_true")
    step.add_argument("--session")
    exp = subparsers.add_parser("exploit")
    exp.add_argument("--file", required=True)
    args = parser.parse_args()
    try:
        recorder = EvidenceRecorder(args.work_dir)
        if args.action == "init":
            recorder._save(recorder._load())
        elif args.action == "collect":
            # ManagedProcess and LocalProcess both decode UTF-8 explicitly. Write
            # bytes to avoid the Windows console code page and Unicode escaping
            # inflating a valid text+image payload beyond the transfer budget.
            sys.stdout.buffer.write(encode_evidence(recorder.collect()))
        elif args.action == "exploit":
            recorder.set_exploit(args.file)
        else:
            output = recorder._read(args.output_file, 64_000).decode("utf-8", errors="replace") if args.output_file else args.output
            recorder.record_step(args.stage, args.summary, args.command, output, screenshot=not args.web)
            if args.web:
                recorder.capture_web(args.stage, args.summary, session=args.session)
    except Exception as exc:
        # Evidence must never change the outcome of the solving command.
        LOG.warning("evidence operation skipped: %s", exc)


if __name__ == "__main__":
    main()
