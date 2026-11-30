#!/usr/bin/env python3
"""Local CTF benchmark runner for ZorvynCTF.

Imports a JSON manifest of benchmark challenges, runs them against a live
ZorvynCTF server + dispatcher, optionally auto-verifies candidate flags against
`expected_flag`, and outputs a structured Markdown/JSON performance report
(solve rate by category, solve latency, token/USD cost, and failure taxonomy).

Usage:
    python scripts/benchmark_ctf.py --manifest scripts/benchmark_sample.json \
        --server http://127.0.0.1:8000 --timeout 600 --output bench_report.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests


def classify_failure(entry: dict[str, Any]) -> str:
    """Classify why an unsolved benchmark challenge did not solve."""
    if entry.get("solved"):
        return "solved"
    if entry.get("budget_exceeded"):
        return "budget_exceeded"
    if entry.get("stagnant"):
        return "stagnant"
    if int(entry.get("intent_count", 0)) == 0:
        return "no_intents_dispatched"
    return "timeout_or_unsolved"


def summarize_benchmark_results(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute overall and per-category CTF benchmark metrics."""
    total = len(entries)
    solved_items = [e for e in entries if e.get("solved")]
    solved_count = len(solved_items)
    by_category: dict[str, dict[str, Any]] = {}
    failure_reasons: dict[str, int] = {}

    for item in entries:
        cat = str(item.get("category") or "other")
        bucket = by_category.setdefault(
            cat,
            {"total": 0, "solved": 0, "cost_usd": 0.0, "intents": 0},
        )
        bucket["total"] += 1
        if item.get("solved"):
            bucket["solved"] += 1
        else:
            reason = classify_failure(item)
            failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
        bucket["cost_usd"] = round(bucket["cost_usd"] + float(item.get("cost_usd", 0.0)), 4)
        bucket["intents"] += int(item.get("intent_count", 0))

    solve_times = [
        float(e["solve_seconds"])
        for e in solved_items
        if e.get("solve_seconds") is not None
    ]
    total_cost = round(sum(float(e.get("cost_usd", 0.0)) for e in entries), 4)
    total_tokens = sum(int(e.get("total_tokens", 0)) for e in entries)
    avg_intents = round(
        sum(int(e.get("intent_count", 0)) for e in entries) / total, 2
    ) if total else 0.0

    return {
        "total": total,
        "solved": solved_count,
        "solve_rate": round((solved_count / total) * 100, 1) if total else 0.0,
        "avg_solve_seconds": round(sum(solve_times) / len(solve_times), 1) if solve_times else None,
        "total_cost_usd": total_cost,
        "avg_cost_usd": round(total_cost / total, 4) if total else 0.0,
        "total_tokens": total_tokens,
        "avg_intents": avg_intents,
        "by_category": by_category,
        "failure_reasons": failure_reasons,
    }


def format_markdown_report(summary: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    lines = [
        "# ZorvynCTF Benchmark Report",
        "",
        f"- **Solve Rate**: {summary['solved']}/{summary['total']} ({summary['solve_rate']}%)",
        f"- **Avg Solve Time**: {summary['avg_solve_seconds']}s" if summary["avg_solve_seconds"] is not None else "- **Avg Solve Time**: N/A",
        f"- **Total Cost**: ${summary['total_cost_usd']:.4f} (avg ${summary['avg_cost_usd']:.4f}/challenge)",
        f"- **Total Tokens**: {summary['total_tokens']:,} | **Avg Intents**: {summary['avg_intents']}",
        "",
        "## By Category",
        "",
        "| Category | Solved | Rate | Cost (USD) | Intents |",
        "| :--- | ---: | ---: | ---: | ---: |",
    ]
    for cat, stats in sorted(summary["by_category"].items()):
        rate = round((stats["solved"] / stats["total"]) * 100, 1) if stats["total"] else 0.0
        lines.append(
            f"| {cat} | {stats['solved']}/{stats['total']} | {rate}% | ${stats['cost_usd']:.4f} | {stats['intents']} |"
        )

    if summary["failure_reasons"]:
        lines += ["", "## Failure Root Causes", ""]
        for reason, count in sorted(summary["failure_reasons"].items(), key=lambda kv: -kv[1]):
            lines.append(f"- `{reason}`: {count}")

    lines += [
        "",
        "## Challenge Breakdown",
        "",
        "| Challenge | Category | Status | Time (s) | Intents | Cost (USD) |",
        "| :--- | :--- | :--- | ---: | ---: | ---: |",
    ]
    for entry in entries:
        status = "SOLVED" if entry.get("solved") else classify_failure(entry)
        sec = f"{entry['solve_seconds']:.1f}" if entry.get("solve_seconds") is not None else "-"
        lines.append(
            f"| {entry['title']} | {entry['category']} | {status} | {sec} | {entry.get('intent_count', 0)} | ${float(entry.get('cost_usd', 0.0)):.4f} |"
        )
    return "\n".join(lines)


def _session(token: str) -> requests.Session:
    s = requests.Session()
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def run_benchmark(
    server: str,
    manifest_path: Path,
    timeout: int,
    poll: int,
    token: str,
    flag_prefix: str,
    output: Path | None,
) -> int:
    base = server.rstrip("/")
    sess = _session(token)
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw:
        raise SystemExit("Manifest must be a non-empty JSON list of challenges.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    comp = sess.post(
        f"{base}/competitions",
        json={"name": f"[BENCH] {manifest_path.stem} {stamp}", "flag_prefix": flag_prefix},
        timeout=15,
    )
    comp.raise_for_status()
    comp_id = comp.json()["id"]

    created: dict[str, dict[str, Any]] = {}
    started_at = time.monotonic()
    for item in raw:
        resp = sess.post(
            f"{base}/challenges",
            json={
                "competition_id": comp_id,
                "title": item["title"],
                "category": item.get("category", "misc"),
                "difficulty": int(item.get("difficulty", 1)),
                "points": int(item.get("points", 100)),
                "description": item.get("description", ""),
                "env_url": item.get("env_url", ""),
                "goal_text": item.get("goal_text", ""),
            },
            timeout=15,
        )
        resp.raise_for_status()
        ch = resp.json()
        for rel_att in item.get("attachments", []) or []:
            att_path = (manifest_path.parent / rel_att).resolve()
            if att_path.is_file():
                with att_path.open("rb") as fh:
                    up = sess.post(
                        f"{base}/challenges/{ch['id']}/attachments",
                        files={"file": (att_path.name, fh)},
                        timeout=60,
                    )
                    up.raise_for_status()
        created[ch["id"]] = {
            "id": ch["id"],
            "project_id": ch["project_id"],
            "title": ch["title"],
            "category": ch["category"],
            "expected_flag": str(item.get("expected_flag") or "").strip(),
            "solved": False,
            "solve_seconds": None,
            "budget_exceeded": False,
            "stagnant": False,
            "intent_count": 0,
            "cost_usd": 0.0,
            "total_tokens": 0,
        }

    print(f"Started benchmark competition={comp_id} challenges={len(created)} timeout={timeout}s")
    try:
        while (time.monotonic() - started_at) < timeout:
            challenges = sess.get(
                f"{base}/challenges", params={"competition_id": comp_id}, timeout=15
            ).json()
            candidates = sess.get(
                f"{base}/challenges/flag-candidates",
                params={"competition_id": comp_id},
                timeout=15,
            ).json()
            elapsed = time.monotonic() - started_at
            all_done = True
            for ch in challenges:
                rec = created.get(ch["id"])
                if rec is None:
                    continue
                proj = ch.get("project") or {}
                rec["intent_count"] = int(proj.get("intent_count", 0))
                if ch["status"] == "solved":
                    if not rec["solved"]:
                        rec["solved"] = True
                        rec["solve_seconds"] = round(elapsed, 1)
                    continue
                expected = rec["expected_flag"]
                if expected and ch["id"] in candidates:
                    for cand in candidates[ch["id"]]:
                        if cand.get("flag") == expected:
                            sess.post(
                                f"{base}/challenges/{ch['id']}/flags",
                                json={"flag": expected, "result": "correct", "note": "benchmark auto-verify"},
                                timeout=15,
                            )
                            rec["solved"] = True
                            rec["solve_seconds"] = round(elapsed, 1)
                            break
                if not rec["solved"] and ch["status"] == "running":
                    all_done = False
            if all_done:
                break
            time.sleep(poll)
    except KeyboardInterrupt:
        print("\nInterrupted; collecting partial benchmark results...")
    finally:
        # Pause any still-running benchmark challenges so workers stop spending tokens
        sess.put(
            f"{base}/competitions/{comp_id}/challenges/status",
            json={"status": "stopped"},
            timeout=15,
        )

    usage = sess.get(f"{base}/stats/usage", params={"competition_id": comp_id}, timeout=15).json()
    by_ch_usage = {u["challenge_id"]: u for u in usage.get("by_challenge", [])}
    budget_events = sess.get(
        f"{base}/events", params={"include_kind": "project.budget_exceeded", "limit": 200}, timeout=15
    ).json()
    budget_projects = {e["project_id"] for e in budget_events}
    stagnant_resp = sess.get(f"{base}/projects/stagnant", timeout=15).json()
    stagnant_projects = set(stagnant_resp.get("project_ids", []))

    for ch_id, rec in created.items():
        u = by_ch_usage.get(ch_id) or {}
        rec["cost_usd"] = float(u.get("cost_usd", 0.0))
        rec["total_tokens"] = int(u.get("input_tokens", 0)) + int(u.get("output_tokens", 0))
        rec["budget_exceeded"] = rec["project_id"] in budget_projects
        rec["stagnant"] = rec["project_id"] in stagnant_projects

    entries = list(created.values())
    summary = summarize_benchmark_results(entries)
    report_md = format_markdown_report(summary, entries)
    print("\n" + report_md)
    if output is not None:
        output.write_text(
            json.dumps({"competition_id": comp_id, "summary": summary, "entries": entries}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\nSaved JSON report to {output}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a local CTF benchmark against ZorvynCTF.")
    parser.add_argument("--manifest", required=True, type=Path, help="Path to JSON challenge manifest")
    parser.add_argument("--server", default="http://127.0.0.1:8000", help="ZorvynCTF server URL")
    parser.add_argument("--timeout", type=int, default=600, help="Total benchmark timeout in seconds")
    parser.add_argument("--poll", type=int, default=5, help="Polling interval in seconds")
    parser.add_argument("--flag-prefix", default="", help="Optional competition flag_prefix")
    parser.add_argument("--token", default=os.environ.get("ZORVYN_ACCESS_TOKEN", ""), help="Optional ZORVYN_ACCESS_TOKEN")
    parser.add_argument("--output", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()
    return run_benchmark(
        server=args.server,
        manifest_path=args.manifest,
        timeout=args.timeout,
        poll=args.poll,
        token=args.token,
        flag_prefix=args.flag_prefix,
        output=args.output,
    )


if __name__ == "__main__":
    raise SystemExit(main())
