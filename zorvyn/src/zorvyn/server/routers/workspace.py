"""Read-only workspace file browser & download for human-AI handoff."""

from __future__ import annotations

import io
import json
import logging
import os
import tarfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from zorvyn.server.db import get_conn

LOG = logging.getLogger("zorvyn.server.workspace")

router = APIRouter(tags=["workspace"])

CONTAINER_PREFIX = "zorvyn-dispatch-"
CONTAINER_WORKSPACE_ROOT = "/home/kali/workspace"
MAX_LIST_FILES = 200
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024
MAX_PREVIEW_BYTES = 64 * 1024
_SKIP_DIRS = frozenset({".git", "__pycache__", "node_modules", ".venv", ".cache"})


def _safe_rel_path(raw: str) -> PurePosixPath:
    cleaned = (raw or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or "\x00" in cleaned:
        raise HTTPException(400, "Invalid workspace path")
    rel = PurePosixPath(cleaned)
    if rel.is_absolute() or any(part in ("", ".", "..") for part in rel.parts):
        raise HTTPException(400, "Path traversal is not allowed")
    return rel


def _challenge_project_or_404(challenge_id: str) -> tuple[str, str, dict, dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, project_id FROM challenges WHERE id = ?",
            (challenge_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Challenge not found")
        if not row["project_id"]:
            raise HTTPException(409, "Challenge has no backing project")
        cfg = conn.execute(
            "SELECT runtime_json, local_json FROM app_config WHERE id = 1"
        ).fetchone()
        runtime = json.loads(cfg["runtime_json"]) if cfg and cfg["runtime_json"] else {}
        local = json.loads(cfg["local_json"]) if cfg and cfg["local_json"] else {}
        return row["id"], row["project_id"], runtime, local


def _local_workspace_dir(project_id: str, local_cfg: dict) -> Path:
    root_raw = local_cfg.get("workspace_root") if isinstance(local_cfg, dict) else None
    root = Path(root_raw).expanduser() if root_raw else Path.cwd()
    return root / project_id


def _iso_from_epoch(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OSError, OverflowError, ValueError):
        return ""


def _list_local_files(project_dir: Path) -> list[dict]:
    if not project_dir.is_dir():
        return []
    resolved_root = project_dir.resolve()
    items: list[dict] = []
    for path in sorted(resolved_root.rglob("*")):
        if len(items) >= MAX_LIST_FILES:
            break
        try:
            rel = path.relative_to(resolved_root)
        except ValueError:
            continue
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        if len(rel.parts) > 5 or not path.is_file() or path.is_symlink():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append(
            {
                "path": rel.as_posix(),
                "size": stat.st_size,
                "modified_at": _iso_from_epoch(stat.st_mtime),
            }
        )
    items.sort(key=lambda entry: entry["modified_at"], reverse=True)
    return items


def _list_container_files(project_id: str) -> dict:
    try:
        import docker
        from docker.errors import NotFound
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "backend": "container", "reason": str(exc), "files": []}

    name = f"{CONTAINER_PREFIX}{project_id.replace('/', '-')}"
    client = None
    try:
        client = docker.from_env()
        container = client.containers.get(name)
    except NotFound:
        return {"available": True, "backend": "container", "files": []}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "backend": "container", "reason": str(exc), "files": []}
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass

    files: list[dict] = []
    if getattr(container, "status", "") == "running":
        try:
            res = container.exec_run(
                [
                    "find",
                    CONTAINER_WORKSPACE_ROOT,
                    "-maxdepth",
                    "4",
                    "-type",
                    "f",
                    "-not",
                    "-path",
                    "*/.git/*",
                    "-not",
                    "-path",
                    "*/__pycache__/*",
                    "-not",
                    "-path",
                    "*/.agents/*",
                    "-not",
                    "-path",
                    "*/.claude/*",
                    "-printf",
                    "%P\t%s\t%T@\n",
                ],
                demux=False,
            )
            output = (res.output or b"").decode("utf-8", errors="replace")
            for line in output.splitlines():
                parts = line.split("\t")
                if len(parts) != 3:
                    continue
                rel_path, raw_size, raw_mtime = parts
                if not rel_path or rel_path.startswith("/") or rel_path in ("AGENTS.md", "CLAUDE.md"):
                    continue
                try:
                    size = int(raw_size)
                    mtime = _iso_from_epoch(float(raw_mtime))
                except ValueError:
                    continue
                files.append({"path": rel_path, "size": size, "modified_at": mtime})
                if len(files) >= MAX_LIST_FILES:
                    break
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "backend": "container", "reason": str(exc), "files": []}
    else:
        # Stopped/exited container: read file listing via get_archive (works on stopped containers!)
        try:
            stream, _ = container.get_archive(CONTAINER_WORKSPACE_ROOT)
            buf = io.BytesIO()
            for chunk in stream:
                buf.write(chunk)
                if buf.tell() > 64 * 1024 * 1024:
                    break
            buf.seek(0)
            with tarfile.open(fileobj=buf, mode="r:*") as tf:
                for member in tf.getmembers():
                    if not member.isfile():
                        continue
                    rel = member.name.lstrip("./")
                    if rel.startswith("workspace/"):
                        rel = rel[len("workspace/"):]
                    if not rel or rel in ("AGENTS.md", "CLAUDE.md"):
                        continue
                    parts = rel.split("/")
                    if any(p in _SKIP_DIRS or p in (".agents", ".claude") for p in parts):
                        continue
                    files.append(
                        {
                            "path": rel,
                            "size": member.size,
                            "modified_at": _iso_from_epoch(float(member.mtime or 0)),
                        }
                    )
                    if len(files) >= MAX_LIST_FILES:
                        break
        except Exception as exc:  # noqa: BLE001
            return {"available": False, "backend": "container", "reason": str(exc), "files": []}

    files.sort(key=lambda entry: entry["modified_at"], reverse=True)
    return {"available": True, "backend": "container", "files": files}


def _read_container_file(project_id: str, rel: PurePosixPath) -> bytes:
    try:
        import docker
        from docker.errors import NotFound
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, f"Docker unavailable: {exc}") from exc

    name = f"{CONTAINER_PREFIX}{project_id.replace('/', '-')}"
    client = None
    try:
        client = docker.from_env()
        container = client.containers.get(name)
        stream, stat = container.get_archive(f"{CONTAINER_WORKSPACE_ROOT}/{rel.as_posix()}")
        declared_size = int((stat or {}).get("size") or 0)
        if declared_size > MAX_DOWNLOAD_BYTES:
            raise HTTPException(413, f"File exceeds {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit")
        buf = io.BytesIO()
        total = 0
        # tar archive overhead allowance: +1MB over raw cap
        tar_limit = MAX_DOWNLOAD_BYTES + 1024 * 1024
        for chunk in stream:
            total += len(chunk)
            if total > tar_limit:
                raise HTTPException(413, f"File exceeds {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit")
            buf.write(chunk)
    except HTTPException:
        raise
    except NotFound as exc:
        raise HTTPException(404, "Workspace file or container not found") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Failed to read container workspace: {exc}") from exc
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass

    buf.seek(0)
    with tarfile.open(fileobj=buf, mode="r:*") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            if member.size > MAX_DOWNLOAD_BYTES:
                raise HTTPException(413, f"File exceeds {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit")
            extracted = tf.extractfile(member)
            if extracted is not None:
                return extracted.read()
    raise HTTPException(404, "Workspace file not found or not a regular file")


@router.get("/challenges/{challenge_id}/workspace/files")
def list_workspace_files(challenge_id: str):
    """Read-only listing of files inside a challenge's execution workspace."""
    _, project_id, runtime, local_cfg = _challenge_project_or_404(challenge_id)
    execution = runtime.get("execution", "container")
    if execution == "local":
        project_dir = _local_workspace_dir(project_id, local_cfg)
        return {
            "available": True,
            "backend": "local",
            "files": _list_local_files(project_dir),
        }
    return _list_container_files(project_id)


@router.get("/challenges/{challenge_id}/workspace/download")
def download_workspace_file(
    challenge_id: str,
    path: str = Query(..., min_length=1),
    inline: bool = Query(default=False),
):
    """Download one regular file from a challenge's execution workspace."""
    rel = _safe_rel_path(path)
    _, project_id, runtime, local_cfg = _challenge_project_or_404(challenge_id)
    execution = runtime.get("execution", "container")

    if execution == "local":
        project_dir = _local_workspace_dir(project_id, local_cfg).resolve()
        candidate = (project_dir / Path(*rel.parts)).resolve()
        if not candidate.is_relative_to(project_dir):
            raise HTTPException(400, "Path escapes project workspace")
        if not candidate.is_file() or candidate.is_symlink():
            raise HTTPException(404, "Workspace file not found")
        if candidate.stat().st_size > MAX_DOWNLOAD_BYTES:
            raise HTTPException(413, f"File exceeds {MAX_DOWNLOAD_BYTES // (1024 * 1024)} MB limit")
        content = candidate.read_bytes()
    else:
        content = _read_container_file(project_id, rel)

    filename = rel.name
    ascii_name = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in filename) or "file.bin"
    pretty_name = quote(filename)
    if inline:
        import mimetypes

        guessed, _ = mimetypes.guess_type(filename)
        media_type = guessed or "application/octet-stream"
        disposition = f'inline; filename="{ascii_name}"; filename*=UTF-8\'\'{pretty_name}'
    else:
        media_type = "application/octet-stream"
        disposition = f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{pretty_name}'
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": disposition},
    )


@router.get("/challenges/{challenge_id}/workspace/preview")
def preview_workspace_file(challenge_id: str, path: str = Query(..., min_length=1)):
    """Read-only UTF-8 text preview (up to 64 KB) for a workspace file."""
    rel = _safe_rel_path(path)
    _, project_id, runtime, local_cfg = _challenge_project_or_404(challenge_id)
    execution = runtime.get("execution", "container")

    if execution == "local":
        project_dir = _local_workspace_dir(project_id, local_cfg).resolve()
        candidate = (project_dir / Path(*rel.parts)).resolve()
        if not candidate.is_relative_to(project_dir):
            raise HTTPException(400, "Path escapes project workspace")
        if not candidate.is_file() or candidate.is_symlink():
            raise HTTPException(404, "Workspace file not found")
        size = candidate.stat().st_size
        with candidate.open("rb") as fh:
            raw = fh.read(MAX_PREVIEW_BYTES + 1)
    else:
        full = _read_container_file(project_id, rel)
        size = len(full)
        raw = full[: MAX_PREVIEW_BYTES + 1]

    truncated = len(raw) > MAX_PREVIEW_BYTES or size > MAX_PREVIEW_BYTES
    sample = raw[:MAX_PREVIEW_BYTES]
    is_binary = b"\x00" in sample[:4096]
    return {
        "path": rel.as_posix(),
        "size": size,
        "truncated": truncated,
        "binary": is_binary,
        "content": "" if is_binary else sample.decode("utf-8", errors="replace"),
    }


@router.get("/challenges/{challenge_id}/archive.zip")
def download_challenge_archive(challenge_id: str):
    """Export a self-contained .zip archive (metadata, graph, timeline, writeup, flags, workspace)."""
    import zipfile
    from zorvyn.server.routers.export import _export_timeline, _export_yaml

    _, project_id, runtime, local_cfg = _challenge_project_or_404(challenge_id)
    with get_conn() as conn:
        ch = conn.execute("SELECT * FROM challenges WHERE id = ?", (challenge_id,)).fetchone()
        if ch is None:
            raise HTTPException(404, "Challenge not found")
        flags = [
            dict(r)
            for r in conn.execute(
                "SELECT flag, result, source, note, created_at FROM challenge_flags WHERE challenge_id = ? ORDER BY created_at",
                (challenge_id,),
            ).fetchall()
        ]
        wp_row = conn.execute(
            "SELECT markdown FROM challenge_writeups WHERE challenge_id = ? ORDER BY updated_at DESC LIMIT 1",
            (challenge_id,),
        ).fetchone()
        graph_yaml = _export_yaml(conn, project_id)
        timeline_txt = _export_timeline(conn, project_id)

    buf = io.BytesIO()
    max_file_bytes = 5 * 1024 * 1024
    max_total_bytes = 30 * 1024 * 1024
    written_total = 0

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        meta = {k: ch[k] for k in ch.keys()}
        meta["flags"] = flags
        zf.writestr("challenge.json", json.dumps(meta, ensure_ascii=False, indent=2))
        zf.writestr("graph.yaml", graph_yaml)
        zf.writestr("timeline.txt", timeline_txt)
        if wp_row and wp_row["markdown"]:
            zf.writestr("writeup.md", wp_row["markdown"])

        if runtime.get("execution", "container") == "local":
            project_dir = _local_workspace_dir(project_id, local_cfg)
            if project_dir.is_dir():
                root_resolved = project_dir.resolve()
                for dirpath, dirnames, filenames in os.walk(project_dir, followlinks=False):
                    dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
                    for fn in filenames:
                        full = Path(dirpath) / fn
                        if full.is_symlink() or not full.is_file():
                            continue
                        try:
                            resolved = full.resolve()
                            if not resolved.is_relative_to(root_resolved):
                                continue
                            sz = resolved.stat().st_size
                            if sz > max_file_bytes or written_total + sz > max_total_bytes:
                                continue
                            rel_posix = resolved.relative_to(root_resolved).as_posix()
                            zf.write(resolved, arcname=f"workspace/{rel_posix}")
                            written_total += sz
                        except OSError:
                            continue

    title_slug = "".join(
        c if (c.isalnum() or c in "-_") else "_" for c in (ch["title"] or challenge_id)
    ).strip("_") or challenge_id
    filename = f"{title_slug}-archive.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/challenges/{challenge_id}/retest")
def retest_challenge_exploit(challenge_id: str, body: dict | None = None):
    """Re-run an existing workspace exploit script (exp.py / solve.py) against a new env_url."""
    import re
    import subprocess
    import sys
    import time

    payload = body or {}
    new_env_url = str(payload.get("env_url") or "").strip()
    raw_script = str(payload.get("script_path") or "").strip()
    timeout_s = max(5, min(int(payload.get("timeout_seconds") or 30), 120))

    _, project_id, runtime, local_cfg = _challenge_project_or_404(challenge_id)
    with get_conn() as conn:
        ch = conn.execute(
            "SELECT id, competition_id, env_url FROM challenges WHERE id = ?",
            (challenge_id,),
        ).fetchone()
        if ch is None:
            raise HTTPException(404, "Challenge not found")
        comp = conn.execute(
            "SELECT flag_prefix FROM competitions WHERE id = ?",
            (ch["competition_id"],),
        ).fetchone()
        flag_prefix = (comp["flag_prefix"] or "").strip() if comp else ""
        if new_env_url:
            conn.execute(
                "UPDATE challenges SET env_url = ? WHERE id = ?",
                (new_env_url, challenge_id),
            )
            target_url = new_env_url
        else:
            target_url = (ch["env_url"] or "").strip()

    execution = runtime.get("execution", "container")
    started = time.perf_counter()

    if execution == "local":
        project_dir = _local_workspace_dir(project_id, local_cfg).resolve()
        if not project_dir.is_dir():
            raise HTTPException(404, "Project workspace directory not found")
        if raw_script:
            rel = _safe_rel_path(raw_script)
            script_file = (project_dir / Path(*rel.parts)).resolve()
            if not script_file.is_relative_to(project_dir) or not script_file.is_file():
                raise HTTPException(404, f"Exploit script not found: {raw_script}")
        else:
            script_file = None
            for cand in ("exp.py", "solve.py", "exploit.py"):
                p = project_dir / cand
                if p.is_file():
                    script_file = p
                    break
            if script_file is None:
                raise HTTPException(
                    404, "No exp.py / solve.py / exploit.py found in workspace; specify script_path"
                )
        rel_str = script_file.relative_to(project_dir).as_posix()
        env = os.environ.copy()
        if target_url:
            env["TARGET_URL"] = target_url
            env["ENV_URL"] = target_url
        try:
            proc = subprocess.run(
                [sys.executable, str(script_file)],
                cwd=str(project_dir),
                env=env,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout_s,
            )
            exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            exit_code = 124
            stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            stderr = f"Retest timed out after {timeout_s}s"
    else:
        rel = _safe_rel_path(raw_script or "exp.py")
        rel_str = rel.as_posix()
        cname = f"{CONTAINER_PREFIX}{project_id}"
        cmd = [
            "docker",
            "exec",
            "-w",
            CONTAINER_WORKSPACE_ROOT,
            "-e",
            f"TARGET_URL={target_url}",
            "-e",
            f"ENV_URL={target_url}",
            cname,
            "python3",
            f"{CONTAINER_WORKSPACE_ROOT}/{rel_str}",
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout_s,
            )
            exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired:
            exit_code, stdout, stderr = 124, "", f"Retest timed out after {timeout_s}s"

    duration_ms = int((time.perf_counter() - started) * 1000)
    combined = f"{stdout}\n{stderr}"
    if flag_prefix:
        pat = re.compile(re.escape(flag_prefix) + r"[^\s{}]{2,160}\}")
    else:
        pat = re.compile(r"[A-Za-z0-9_]{2,16}\{[^\s{}]{4,160}\}")
    detected_flags = sorted(set(pat.findall(combined)))

    return {
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "script_path": rel_str,
        "env_url": target_url,
        "stdout": stdout[:16384],
        "stderr": stderr[:8192],
        "detected_flags": detected_flags,
        "duration_ms": duration_ms,
    }


def _docker_container_states() -> dict[str, str]:
    """Return {container_name: state} for all zorvyn-dispatch-* containers via one fast CLI call."""
    import subprocess

    try:
        proc = subprocess.run(
            [
                "docker",
                "ps",
                "-a",
                "--filter",
                f"name={CONTAINER_PREFIX}",
                "--format",
                "{{.Names}}|{{.State}}",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return {}
        states: dict[str, str] = {}
        for line in proc.stdout.splitlines():
            if "|" in line:
                name, state = line.split("|", 1)
                states[name.strip()] = state.strip().lower()
        return states
    except Exception:  # noqa: BLE001
        return {}


@router.get("/challenges/{challenge_id}/container-status")
def get_challenge_container_status(challenge_id: str):
    """Return live Docker container presence/state for a single challenge."""
    _, project_id, runtime, _ = _challenge_project_or_404(challenge_id)
    if runtime.get("execution", "container") != "container":
        return {"exists": False, "state": "local", "container_name": ""}
    cname = f"{CONTAINER_PREFIX}{project_id.replace('/', '-')}"
    states = _docker_container_states()
    state = states.get(cname, "missing")
    return {"exists": state != "missing", "state": state, "container_name": cname}


@router.get("/competitions/{competition_id}/containers")
def get_competition_containers(competition_id: str):
    """Return live container presence/breakdown for every challenge in a competition."""
    with get_conn() as conn:
        comp = conn.execute(
            "SELECT id, name FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        if comp is None:
            raise HTTPException(404, "Competition not found")
        rows = conn.execute(
            "SELECT id, title, project_id FROM challenges WHERE competition_id = ? ORDER BY created_at",
            (competition_id,),
        ).fetchall()

    states = _docker_container_states()
    by_challenge: dict[str, str] = {}
    items: list[dict] = []
    running_count = 0
    stopped_count = 0
    deleted_count = 0

    for r in rows:
        pid = r["project_id"] or ""
        cname = f"{CONTAINER_PREFIX}{pid.replace('/', '-')}" if pid else ""
        st = states.get(cname, "missing") if cname else "missing"
        by_challenge[r["id"]] = st
        items.append({"challenge_id": r["id"], "title": r["title"], "state": st})
        if st == "running":
            running_count += 1
        elif st != "missing":
            stopped_count += 1
        else:
            deleted_count += 1

    return {
        "competition_id": competition_id,
        "total_challenges": len(rows),
        "existing_count": running_count + stopped_count,
        "running_count": running_count,
        "stopped_count": stopped_count,
        "deleted_count": deleted_count,
        "by_challenge": by_challenge,
        "items": items,
    }


@router.delete("/competitions/{competition_id}/containers")
def delete_competition_containers(competition_id: str):
    """Manually force-remove all existing worker containers belonging to a competition."""
    import subprocess

    with get_conn() as conn:
        comp = conn.execute(
            "SELECT id FROM competitions WHERE id = ?", (competition_id,)
        ).fetchone()
        if comp is None:
            raise HTTPException(404, "Competition not found")
        rows = conn.execute(
            "SELECT id, project_id FROM challenges WHERE competition_id = ?",
            (competition_id,),
        ).fetchall()

    states = _docker_container_states()
    targets = [
        f"{CONTAINER_PREFIX}{r['project_id'].replace('/', '-')}"
        for r in rows
        if r["project_id"] and f"{CONTAINER_PREFIX}{r['project_id'].replace('/', '-')}" in states
    ]
    if not targets:
        return {"competition_id": competition_id, "removed": 0, "failed": 0, "total": 0}

    removed = 0
    failed = 0
    for cname in targets:
        try:
            proc = subprocess.run(
                ["docker", "rm", "-f", cname],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0:
                removed += 1
            else:
                failed += 1
        except Exception:  # noqa: BLE001
            failed += 1
    return {
        "competition_id": competition_id,
        "removed": removed,
        "failed": failed,
        "total": len(targets),
    }
