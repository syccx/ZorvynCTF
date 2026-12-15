"""CTF+ AI 评测平台适配器：通过官方 ctfpc9n-cli 执行鉴权、拉题、靶机控制与 Flag 提交。

安全约束：
- 授权凭证仅通过进程 stdin 传入（--token-stdin），绝不写入命令行参数或日志。
- Flag 提交仅通过进程 stdin 传入（--flag-stdin），每次写操作生成独立 requestId。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

DEFAULT_API_BASE = "https://www.ctfplus.cn/api"


def _find_cli() -> str:
    """定位官方 ctfpc9n-cli 可执行文件（优先 zorvyn/bin/，其次 PATH）。"""
    env_bin = os.environ.get("ZORVYN_CTFPLUS_CLI", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    # zorvyn/src/zorvyn/server/ctfplus.py -> zorvyn/bin/ctfpc9n-cli(.exe)
    repo_zorvyn = Path(__file__).resolve().parents[3]
    for name in ("ctfpc9n-cli.exe", "ctfpc9n-cli"):
        candidate = repo_zorvyn / "bin" / name
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("ctfpc9n-cli")
    if found:
        return found
    raise RuntimeError(
        "未找到 ctfpc9n-cli 可执行文件，请将其放置于 zorvyn/bin/ctfpc9n-cli.exe 或加入 PATH"
    )


def parse_target(base_url_or_run: str) -> tuple[str, str]:
    """解析 platform_url 字段为 (api_base, run_id)。

    支持两种写法：
    - 纯 runId：'fdf7d0d3-...' -> ('https://www.ctfplus.cn/api', 'fdf7d0d3-...')
    - 带自定义 API：'https://www.ctfplus.cn/api#fdf7d0d3-...'
    """
    raw = (base_url_or_run or "").strip()
    if "#" in raw:
        api_base, run_id = raw.split("#", 1)
        return (api_base.strip().rstrip("/") or DEFAULT_API_BASE, run_id.strip())
    if raw.startswith("http://") or raw.startswith("https://"):
        return (raw.rstrip("/"), "")
    return (DEFAULT_API_BASE, raw)


def _session_name(run_id: str) -> str:
    suffix = (run_id or "default")[:24].replace(" ", "-")
    return f"zorvyn-eval-{suffix}"


def _run_cli(
    args: list[str],
    *,
    session: str,
    stdin_text: str | None = None,
    timeout: int = 30,
) -> dict[str, Any]:
    cli = _find_cli()
    cmd = [cli, "--session", session, *args]
    proc = subprocess.run(
        cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    out = (proc.stdout or "").strip()
    if not out:
        err = (proc.stderr or "").strip()
        raise RuntimeError(f"ctfpc9n-cli 执行失败 (exit={proc.returncode}): {err[:240]}")
    try:
        payload = json.loads(out)
    except ValueError as exc:
        raise RuntimeError(f"ctfpc9n-cli 返回非 JSON: {out[:240]}") from exc
    if not payload.get("ok"):
        err_obj = payload.get("error") or {}
        msg = err_obj.get("message") or out[:240]
        code = err_obj.get("code") or "error"
        raise RuntimeError(f"CTF+ CLI 错误 [{code}]: {msg}")
    return payload.get("data") or {}


def ensure_login(session: str, token: str, api_base: str = DEFAULT_API_BASE) -> None:
    raw = (token or "").strip()
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("token"):
                raw = str(parsed["token"]).strip()
        except ValueError:
            pass
    if not raw:
        raise RuntimeError("缺少 CTF+ AI 评测凭证（Token）")
    _run_cli(
        ["evaluation", "auth", "login", "--api-base", api_base, "--token-stdin"],
        session=session,
        stdin_text=f"{raw}\n",
        timeout=20,
    )


def test_connection(base_url_or_run: str, token: str) -> dict[str, Any]:
    """验证 CTF+ 凭证有效且可读取评测 Run 列表。"""
    api_base, run_id = parse_target(base_url_or_run)
    session = _session_name(run_id)
    try:
        ensure_login(session, token, api_base)
        data = _run_cli(["evaluation", "runs"], session=session, timeout=20)
    except Exception as exc:
        return {"ok": False, "detail": str(exc)}

    runs = data.get("items") or data.get("runs") or (data if isinstance(data, list) else [])
    if run_id:
        matched = next(
            (r for r in runs if isinstance(r, dict) and str(r.get("id") or r.get("runId")) == run_id),
            None,
        )
        if matched:
            status = matched.get("status", "unknown")
            return {
                "ok": True,
                "detail": f"连接成功，已定位评测 Run（状态: {status}）",
                "auth_mode": "ctfpc9n-cli",
            }
        return {
            "ok": True,
            "detail": f"凭证有效（可见 {len(runs)} 个评测），但未在列表中匹配到 Run ID: {run_id}",
            "auth_mode": "ctfpc9n-cli",
        }
    return {
        "ok": True,
        "detail": f"凭证有效，当前可见 {len(runs)} 个 AI 评测任务",
        "auth_mode": "ctfpc9n-cli",
    }


def list_challenges(base_url_or_run: str, token: str, *, max_pages: int = 40) -> list[dict[str, Any]]:
    """分页拉取评测题单（自动跳过 locked=true 的已锁定题目）。"""
    api_base, run_id = parse_target(base_url_or_run)
    if not run_id:
        raise RuntimeError("请在平台地址中填写 CTF+ 评测 Run ID（或 apiBase#runId）")
    session = _session_name(run_id)
    ensure_login(session, token, api_base)

    items: list[dict[str, Any]] = []
    page = 1
    page_size = 100
    while page <= max_pages:
        data = _run_cli(
            [
                "evaluation",
                "challenge",
                "list",
                "--run-id",
                run_id,
                "--page",
                str(page),
                "--page-size",
                str(page_size),
            ],
            session=session,
            timeout=30,
        )
        batch = data.get("items") or []
        for ch in batch:
            if ch.get("locked"):
                continue
            items.append(ch)
        total = int(data.get("total") or 0)
        if not batch or page * page_size >= total:
            break
        page += 1
    return items


def submit_flag(base_url_or_run: str, token: str, challenge_id: str, flag: str) -> dict[str, Any]:
    """通过 stdin 提交 Flag 到 CTF+ 评测平台。"""
    api_base, run_id = parse_target(base_url_or_run)
    if not run_id:
        raise RuntimeError("缺少 CTF+ 评测 Run ID")
    session = _session_name(run_id)
    ensure_login(session, token, api_base)
    req_id = f"zorvyn-flag-{uuid.uuid4().hex[:16]}"
    data = _run_cli(
        [
            "evaluation",
            "submission",
            "flag",
            "--run-id",
            run_id,
            "--challenge-id",
            str(challenge_id),
            "--request-id",
            req_id,
            "--flag-stdin",
        ],
        session=session,
        stdin_text=f"{flag.strip()}\n",
        timeout=30,
    )
    correct = bool(data.get("correct"))
    already = bool(data.get("alreadySolved"))
    return {
        "ok": correct or already,
        "status": "already_solved" if already else ("correct" if correct else "incorrect"),
        "detail": "已解出" if already else ("Flag 正确" if correct else "Flag 错误"),
    }


def inspect_runtime(base_url_or_run: str, token: str, challenge_id: str) -> dict[str, Any]:
    """查询单题动态靶机当前状态与 endpoints 列表。"""
    api_base, run_id = parse_target(base_url_or_run)
    session = _session_name(run_id)
    ensure_login(session, token, api_base)
    return _run_cli(
        [
            "evaluation",
            "runtime",
            "inspect",
            "--run-id",
            run_id,
            "--challenge-id",
            str(challenge_id),
        ],
        session=session,
        timeout=30,
    )


def start_runtime(base_url_or_run: str, token: str, challenge_id: str) -> dict[str, Any]:
    """按需启动单题动态靶机，并短轮询 inspect 等待 endpoints 就绪。"""
    import time

    api_base, run_id = parse_target(base_url_or_run)
    session = _session_name(run_id)
    ensure_login(session, token, api_base)
    req_id = f"zorvyn-rt-start-{uuid.uuid4().hex[:14]}"
    rt = _run_cli(
        [
            "evaluation",
            "runtime",
            "start",
            "--run-id",
            run_id,
            "--challenge-id",
            str(challenge_id),
            "--request-id",
            req_id,
        ],
        session=session,
        timeout=60,
    )
    if format_endpoints(rt):
        return rt
    for _ in range(10):
        time.sleep(2)
        try:
            inspected = inspect_runtime(base_url_or_run, token, challenge_id)
            if format_endpoints(inspected):
                return inspected
        except Exception:  # noqa: BLE001
            continue
    return rt


def download_attachment(
    base_url_or_run: str,
    token: str,
    challenge_id: str,
    attachment_id: str,
    output_path: str | Path,
) -> dict[str, Any]:
    """下载 CTF+ 评测题目附件到指定路径（若已存在则先跳过）。"""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        return {"output": str(out), "bytes": out.stat().st_size, "fileName": out.name}
    api_base, run_id = parse_target(base_url_or_run)
    session = _session_name(run_id)
    ensure_login(session, token, api_base)
    return _run_cli(
        [
            "evaluation",
            "attachment",
            "download",
            "--run-id",
            run_id,
            "--challenge-id",
            str(challenge_id),
            "--attachment-id",
            str(attachment_id),
            "--output",
            str(out),
        ],
        session=session,
        timeout=120,
    )


def format_endpoints(runtime_data: dict[str, Any]) -> str:
    """保留服务端返回的所有 endpoints（含 protocol / port / address），区分 HTTP 与原始 TCP。"""
    endpoints = runtime_data.get("endpoints") or []
    parts: list[str] = []
    for ep in endpoints:
        if not isinstance(ep, dict):
            continue
        proto = str(ep.get("protocol") or "").strip().lower()
        addr = str(ep.get("address") or "").strip()
        port = ep.get("port")
        if addr:
            if proto in ("http", "https") and not addr.startswith(("http://", "https://")):
                parts.append(f"{proto}://{addr}")
            elif proto and not addr.startswith(f"{proto}://"):
                parts.append(f"{proto}://{addr}")
            else:
                parts.append(addr)
        elif port:
            parts.append(f"{proto or 'tcp'}:{port}")
    if parts:
        return " | ".join(parts)
    fallback = str(runtime_data.get("endpoint") or "").strip()
    return fallback


def stop_runtime(base_url_or_run: str, token: str, challenge_id: str) -> dict[str, Any]:
    """停止单题动态靶机以释放 3 个并发槽位。"""
    api_base, run_id = parse_target(base_url_or_run)
    session = _session_name(run_id)
    ensure_login(session, token, api_base)
    req_id = f"zorvyn-rt-stop-{uuid.uuid4().hex[:14]}"
    return _run_cli(
        [
            "evaluation",
            "runtime",
            "stop",
            "--run-id",
            run_id,
            "--challenge-id",
            str(challenge_id),
            "--request-id",
            req_id,
        ],
        session=session,
        timeout=30,
    )
