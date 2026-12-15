from __future__ import annotations

import logging
import re
import hashlib
import json
import shutil
import subprocess
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import requests
from docker.errors import DockerException

from zorvyn.dispatcher.config import DispatchConfig, LocalConfig, WorkerConfig
from zorvyn.dispatcher.models import ReasonCheckpoint, RunningTask
from zorvyn.dispatcher.protocol.client import ZorvynClient
from zorvyn.dispatcher.runtime.cancellation import TaskCancellation
from zorvyn.dispatcher.runtime.containers import ContainerManager
from zorvyn.dispatcher.runtime.local_backend import LocalBackend
from zorvyn.dispatcher.runtime.startup_healthcheck import format_failure_summary, run_startup_healthchecks
from zorvyn.dispatcher.scheduler.retry_state import (
    parse_retry_state_entries,
    serialize_retry_state_entries,
)
from zorvyn.dispatcher.scheduler.worker_select import choose_worker
from zorvyn.dispatcher.workers.registry import get_driver
from zorvyn.dispatcher.tasks.bootstrap import run_bootstrap_task
from zorvyn.dispatcher.tasks.explore import run_explore_task
from zorvyn.dispatcher.tasks.reason import run_reason_task
from zorvyn.server.models import Intent, ProjectDetail, ProjectSummary

LOG = logging.getLogger(__name__)
# A worker whose healthcheck just failed (e.g. a cloud provider while offline)
# is quarantined so dispatch falls through to the next worker instead of
# re-testing the dead one on every tick.
UNHEALTHY_RETRY_AFTER_SECONDS = 300
# 唯一启用 worker 被 unhealthy 时的隔离期：限流（如中转站 30 RPM）窗口只有
# 1 分钟，隔离 300s 只会让全场干等。60s 后重试，任务失败成本由重试承担。
UNHEALTHY_RETRY_AFTER_SINGLE_WORKER_SECONDS = 60
# When startup healthchecks fail for every worker, re-test after this long
# instead of exiting — the run loop stays alive and recovers on its own.
STARTUP_HEALTHCHECK_RETRY_INTERVAL = 120.0
REJECTED_RETRY_AFTER_SECONDS = 5
INTENT_FAILURE_LIMIT = 3
INTENT_RETRY_COOLDOWN_SECONDS = 600
ERROR_SUMMARY_LIMIT = 160
# 连续 failed 退避：failed（任务级失败，非 unhealthy/rejected）没有天然退避，
# 0.118 事故（2026-11-07）曾 348 次无限连烧 token。同一 worker 连续这么多次
# failed/crashed → 挂上 unhealthy 隔离（复用现有机制），给系统性故障一个
# 自愈窗口，也压住烧钱速度。
FAIL_STREAK_BACKOFF_AFTER = 5
FAIL_STREAK_BACKOFF_SECONDS = 600
# 余额/鉴权类错误的长隔离：欠费（402）/key 失效（401/403）不是抖动，60s 重试
# 只会反复烧一轮 healthcheck + 失败记录（真实事故 2026-11-18：deepseek 欠费，
# reason 每 60s 被派一次、失败一次，刷屏半小时）。健康检查能拿到 HTTP 状态码，
# 命中这些状态 → 隔离 30 分钟，等人工充值/换 key。
QUOTA_ERROR_ISOLATION_SECONDS = 30 * 60
# 视为余额/鉴权故障的 healthcheck HTTP 状态码：402 欠费、401/403 鉴权失败。
QUOTA_ERROR_STATUSES = frozenset({401, 402, 403})
# 基础设施告警（daemon 掉线/全场 unhealthy）的最小上报间隔（秒）：
# 事故形态是 dispatcher 对着挂掉的 Docker 刷 24 小时日志而无人知晓
# （2026-11-18），但每 tick 上报会灌爆事件表——10 分钟一条够用。
INFRA_ALERT_MIN_INTERVAL_SECONDS = 600
INFRA_ALERT_RETRY_SECONDS = 30
_SECRET_PATTERNS = (
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+"),
    re.compile(r"(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret)\b\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"(?i)([?&](?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|password)=)[^&\s]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
)
BOOTSTRAP_INTENT_DESCRIPTION = "bootstrap"
BOOTSTRAP_INTENT_CREATOR = "dispatcher.bootstrap"


@dataclass(slots=True)
class WorkerSelection:
    worker: WorkerConfig | None
    blocked_busy: list[str]
    blocked_unhealthy: list[str]
    blocked_rejected: list[str]
    blocked_task_type: list[str]


class DispatcherLoop:
    # Hot-reload bookkeeping with class-level defaults so instances built via
    # DispatcherLoop.__new__ (tests) keep working without setting them.
    server_url: str | None = None
    _dispatch_payload: dict | None = None
    _executor_max_workers: int = 0
    # Docker 不可达时保持 None，由 _ensure_container_manager() 每 tick 重试创建。
    container_manager: LocalBackend | ContainerManager | None = None

    def __init__(self, config_path: Path | None = None, server_url: str | None = None):
        if config_path is None and server_url is None:
            raise ValueError("DispatcherLoop requires either config_path or server_url")
        self.config_path = config_path
        self.server_url = server_url
        if server_url is not None:
            # Server-backed mode: config lives in the database (config center) and is
            # refreshed every tick; the file (when given) is only a startup fallback.
            self.client = ZorvynClient(server_url)
            self.config = self._fetch_remote_config()
            if self.config is None:
                if config_path is None:
                    raise RuntimeError(
                        f"failed to fetch dispatch config from {server_url}: "
                        "make sure the server is running and its configuration is valid"
                    )
                LOG.warning("remote config fetch failed, falling back to file config=%s", config_path)
                self.config = DispatchConfig.load(config_path)
        else:
            assert config_path is not None
            self.config = DispatchConfig.load(config_path)
            self.client = ZorvynClient(self.config.server)
        if self.config.runtime.execution == "local":
            self.container_manager = LocalBackend(self.config.local or LocalConfig())
        else:
            assert self.config.container is not None
            try:
                self.container_manager = ContainerManager(self.config.container)
            except DockerException as exc:
                # Docker Desktop 未启动等情况：不崩溃，进入主循环后每个 tick 重试。
                self.container_manager = None
                LOG.warning(
                    "docker daemon unavailable at startup, will keep retrying error=%s",
                    exc,
                )
        self.executor = ThreadPoolExecutor(max_workers=self.config.runtime.max_workers)
        self.cleanup_executor = ThreadPoolExecutor(max_workers=max(1, min(8, self.config.runtime.max_workers)))
        self._executor_max_workers = self.config.runtime.max_workers
        self.futures: dict[Future[str], RunningTask] = {}
        self.cleanup_futures: dict[Future[bool], tuple[str, str | None, str | None]] = {}
        self.reason_checkpoints: dict[str, ReasonCheckpoint] = {}
        self.runtime_project_ids: set[str] = set()
        self.worker_unhealthy_until: dict[str, float] = {}
        self.worker_quota_error_until: dict[str, float] = {}
        self.worker_rejected_until: dict[tuple[str, str, str], float] = {}
        self._failure_streaks: dict[str, int] = {}
        self._intent_failure_budgets: dict[tuple[str, str, str], tuple[str, int, float]] = {}
        self._task_attempts: dict[tuple[str, str, str], tuple[str, int]] = {}
        self._retry_state_loaded = False
        self._retry_state_dirty = False
        # infra.failing 事件的上游节流（跨 kind 共用一个时间戳即可：daemon
        # 掉线和全场 unhealthy 不会同时出现，都是「环境坏了」的同一告警面）。
        self._last_infra_alert_at: float = 0.0
        self._log_state: dict[str, tuple[int, str, tuple[object, ...]]] = {}
        self._cleanup_pending: set[str] = set()
        self._inactive_cleanup_done: dict[str, str] = {}
        # server 下发的容器清理请求（WP 完成/手动删除）消费游标；None = 尚未快进到最新
        self._cleanup_request_cursor: int | None = None
        self._deferred_cleanup_requests: dict[str, dict] = {}
        self.project_cursor = 0
        self._settings_checked = False
        self._startup_healthchecks_checked = False
        # All workers failed startup healthchecks: re-test after this interval
        # instead of dying — cloud providers flap (offline, quota, gateway 5xx).
        self._startup_retry_after = 0.0

    def close(self) -> None:
        if self.futures:
            LOG.info(
                "dispatcher shutting down waiting_for_tasks=%s running_projects=%s",
                len(self.futures),
                sorted({task.project_id for task in self.futures.values()}),
            )
            for task in list(self.futures.values()):
                task.cancellation.cancel("dispatcher shutdown")
        self.executor.shutdown(wait=True)
        self._reap_futures()
        self._persist_retry_state()
        self.cleanup_executor.shutdown(wait=True)
        if self.container_manager is not None:
            self.container_manager.close()
        self.client.close()

    def run(self, once: bool = False) -> None:
        try:
            while True:
                try:
                    self._refresh_config()
                    if not self._ensure_container_manager():
                        if once:
                            raise DockerException("docker daemon is unavailable")
                        # 容器后端未就绪（Docker 未启动）：仍收割已完成 future，跳过新调度。
                        self._reap_futures()
                        self._reap_cleanup_futures()
                        time.sleep(self.config.runtime.interval)
                        continue
                    self._ensure_retry_state_loaded()
                    self._persist_retry_state()
                    self._sync_external_cooldown_resets()
                    self.run_startup_healthchecks()
                    if not self._settings_checked:
                        self._validate_server_settings()
                        self._settings_checked = True
                    self._reap_futures()
                    self._reap_cleanup_futures()
                    summaries = self.client.list_projects()
                    self._initialize_reason_checkpoints(summaries)
                    self._refresh_runtime_projects(summaries)
                    self._cancel_inactive_tasks(summaries)
                    self._queue_container_cleanups(summaries)
                    self._process_cleanup_requests(summaries)
                    self._dispatch_available(summaries)
                except requests.RequestException as exc:
                    if once:
                        raise
                    LOG.warning(
                        "dispatcher server request failed error=%s retry_in=%ss",
                        exc,
                        self.config.runtime.interval,
                    )
                    time.sleep(self.config.runtime.interval)
                    continue
                except (DockerException, RuntimeError, Exception) as exc:
                    if once:
                        raise
                    LOG.exception(
                        "dispatcher tick unexpected error=%s retry_in=%ss",
                        self._safe_error_summary(exc),
                        self.config.runtime.interval,
                    )
                    time.sleep(self.config.runtime.interval)
                    continue
                if once:
                    break
                time.sleep(self.config.runtime.interval)
        finally:
            self.close()

    def run_startup_healthchecks_only(self) -> None:
        try:
            self.run_startup_healthchecks(show_commands=True, force=True)
        finally:
            self.close()

    def run_startup_healthchecks(self, *, show_commands: bool = False, force: bool = False) -> None:
        if self._startup_healthchecks_checked:
            return
        if self.config.runtime.execution == "local":
            self._run_local_binary_check()
            self._startup_healthchecks_checked = True
            return
        if not force and self.config.runtime.worker_healthcheck == "disabled":
            LOG.info("skip startup worker healthchecks because runtime.worker_healthcheck=disabled")
            self._startup_healthchecks_checked = True
            return
        if not force and time.time() < self._startup_retry_after:
            return
        try:
            self._run_startup_healthchecks(show_commands=show_commands)
        except RuntimeError as exc:
            if force:
                raise
            # Run-loop path: a fully unhealthy worker set (e.g. cloud provider
            # unreachable while offline) must not kill the dispatcher — warn and
            # re-test periodically. `run_startup_healthchecks_only` (force=True)
            # still propagates so the explicit check exits non-zero.
            self._startup_retry_after = time.time() + STARTUP_HEALTHCHECK_RETRY_INTERVAL
            self._log_changed(
                "startup/all-unhealthy",
                logging.WARNING,
                "all workers failed startup healthchecks; retrying in %ss (%s)",
                int(STARTUP_HEALTHCHECK_RETRY_INTERVAL),
                exc,
            )
            return
        self._startup_retry_after = 0.0
        self._startup_healthchecks_checked = True

    def _run_local_binary_check(self) -> None:
        binaries: dict[str, list[str]] = {}
        for worker in self.config.workers:
            binary = get_driver(worker.type, "local").local_binary()
            if binary is None:
                continue
            binaries.setdefault(binary, []).append(worker.name)
        if not binaries:
            return

        LOG.info("[*] Local execution: checking %d worker CLI(s) on this host", len(binaries))
        available: list[str] = []
        missing: list[str] = []
        for binary in sorted(binaries):
            workers = ", ".join(sorted(binaries[binary]))
            path, runnable = self._probe_local_cli(binary)
            if path is None:
                missing.append(binary)
                LOG.error("[-] %-8s not found on PATH (workers: %s)", binary, workers)
            elif runnable:
                available.append(binary)
                LOG.info("[+] %-8s %s (workers: %s)", binary, path, workers)
            else:
                available.append(binary)
                LOG.warning("[!] %-8s %s found but `%s --help` failed (workers: %s)", binary, path, binary, workers)

        if not available:
            raise RuntimeError(
                "local execution: none of the configured worker CLIs are installed on PATH ("
                + ", ".join(sorted(binaries))
                + "). Install them and make sure each runs directly from your shell, then retry."
            )
        if missing:
            LOG.warning(
                "[!] Missing CLIs, their workers cannot run: %s. Install them or drop those workers.",
                ", ".join(sorted(missing)),
            )
        LOG.warning(
            "[!] Local mode uses each CLI's own host config: make sure %s already logged in / "
            "configured and usable directly (e.g. `claude -p ...` works) — Zorvyn injects no API keys.",
            ", ".join(sorted(available)),
        )

    @staticmethod
    def _probe_local_cli(binary: str) -> tuple[str | None, bool]:
        path = shutil.which(binary)
        if path is None:
            return None, False
        try:
            result = subprocess.run(
                [binary, "--help"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            return path, False
        return path, result.returncode == 0

    def _dispatch_available(self, summaries: list[ProjectSummary]) -> None:
        if not getattr(self, "_retry_state_loaded", True):
            self._log_changed(
                "retry-state/dispatch",
                logging.WARNING,
                "skip task dispatch until retry-state is restored from server",
            )
            return
        self._clear_log_state("retry-state/dispatch")
        if len(self.futures) >= self.config.runtime.max_workers:
            self._log_changed(
                "dispatch/global",
                logging.INFO,
                "skip dispatch because max_workers reached running_tasks=%s",
                len(self.futures),
            )
            return
        active = [summary for summary in summaries if summary.status == "active"]
        if not active:
            self._log_changed("dispatch/global", logging.INFO, "skip dispatch because no active projects")
            return

        running_projects = self._ordered_projects(
            [summary for summary in active if summary.id in self.runtime_project_ids]
        )
        idle_projects = self._ordered_projects(
            [summary for summary in active if summary.id not in self.runtime_project_ids]
        )

        dispatched = True
        while dispatched and len(self.futures) < self.config.runtime.max_workers:
            dispatched = False
            for summary in running_projects:
                if self._try_dispatch_project(summary):
                    dispatched = True
                    if len(self.futures) >= self.config.runtime.max_workers:
                        return
            if dispatched:
                continue
            if self._running_project_count(active) >= self.config.runtime.max_running_projects:
                self._log_changed(
                    "dispatch/idle-limit",
                    logging.INFO,
                    "skip idle project dispatch because max_running_projects reached running_projects=%s",
                    self._running_project_count(active),
                )
                return
            for summary in idle_projects:
                if self._running_project_count(active) >= self.config.runtime.max_running_projects:
                    self._log_changed(
                        "dispatch/idle-limit",
                        logging.INFO,
                        "stop idle project dispatch because max_running_projects reached running_projects=%s",
                        self._running_project_count(active),
                    )
                    return
                if self._try_dispatch_project(summary):
                    dispatched = True
                    break

    def _ordered_projects(self, summaries: list[ProjectSummary]) -> list[ProjectSummary]:
        if not summaries:
            return []
        by_priority: dict[int, list[ProjectSummary]] = {}
        for summary in summaries:
            prio = int(getattr(summary, "priority", 0) or 0)
            by_priority.setdefault(prio, []).append(summary)
        ordered: list[ProjectSummary] = []
        for prio in sorted(by_priority.keys(), reverse=True):
            tier = sorted(by_priority[prio], key=lambda item: item.id)
            offset = self.project_cursor % len(tier)
            ordered.extend(tier[offset:] + tier[:offset])
        self.project_cursor += 1
        return ordered

    def _try_dispatch_project(self, summary: ProjectSummary) -> bool:
        skip_scope = f"project:{summary.id}:skip"
        container_name = self.container_manager.container_name(summary.id)
        if container_name in self._cleanup_pending:
            self._log_changed(
                f"{skip_scope}:cleanup_pending",
                logging.DEBUG,
                "skip project=%s because container cleanup is still pending container=%s",
                summary.id,
                container_name,
            )
            return False
        if self._project_running_task_count(summary.id) >= self.config.runtime.max_project_workers:
            self._log_changed(
                f"{skip_scope}:max_project_workers",
                logging.INFO,
                "skip project=%s because max_project_workers reached running_tasks=%s",
                summary.id,
                self._project_running_task_summary(summary.id),
            )
            return False

        project = self.client.get_project(summary.id)
        if project.project.status != "active":
            self._log_changed(
                f"{skip_scope}:status",
                logging.INFO,
                "skip project=%s because status=%s",
                summary.id,
                project.project.status,
            )
            return False
        if self._is_initial_project(project):
            if project.project.reason is not None:
                return False
            if self._project_requires_bootstrap(project):
                return self._dispatch_initial_project(project)
            export_yaml = self.client.export_project(summary.id)
            return self._dispatch_reason(project, export_yaml, "initial")
        if project.project.reason is None:
            reason_trigger = self._reason_trigger(project)
            if reason_trigger is not None:
                graph_signature = self._project_graph_signature(project)
                if self._failure_budget_blocked(summary.id, "reason", None, graph_signature):
                    self._log_changed(
                        f"{skip_scope}:reason_retry_budget",
                        logging.WARNING,
                        "skip reason project=%s because failure retry budget is cooling down",
                        summary.id,
                    )
                    return False
                export_yaml = self.client.export_project(summary.id)
                return self._dispatch_reason(project, export_yaml, reason_trigger)
        running_intent_ids = self._project_running_explore_intents(summary.id)
        unclaimed_intents = [
            intent
            for intent in project.intents
            if intent.to is None
            and intent.worker is None
            and intent.id not in running_intent_ids
            and not self._is_bootstrap_intent(intent)
        ]
        if running_intent_ids and not unclaimed_intents:
            self._log_changed(
                f"{skip_scope}:explore_running",
                logging.DEBUG,
                "skip explore project=%s because all unclaimed intents are already running locally intents=%s",
                summary.id,
                sorted(running_intent_ids),
            )
        if unclaimed_intents:
            graph_signature = self._project_graph_signature(project)
            eligible_intents = [
                intent for intent in unclaimed_intents
                if not self._failure_budget_blocked(summary.id, "explore", intent.id, graph_signature)
            ]
            if not eligible_intents:
                self._log_changed(
                    f"{skip_scope}:intent_retry_budget",
                    logging.WARNING,
                    "skip project=%s because all %s unclaimed intents are cooling down after repeated failures",
                    summary.id,
                    len(unclaimed_intents),
                )
                return False
            oldest = min(eligible_intents, key=lambda i: (i.created_at, i.id))
            export_yaml = self.client.export_project(summary.id)
            return self._dispatch_explore(project, export_yaml, oldest)
        if project.project.reason is not None:
            self._log_changed(
                f"{skip_scope}:reason_claimed",
                logging.DEBUG,
                "skip reason project=%s because reason is already claimed by %s",
                summary.id,
                project.project.reason.worker,
            )
            return False
        self._log_changed(
            f"{skip_scope}:graph_unchanged",
            logging.DEBUG,
            "skip reason project=%s because reason state unchanged facts=%s hints=%s open_intents=%s intents=%s",
            summary.id,
            len(project.facts),
            len(project.hints),
            self._project_open_intent_count(project),
            len(project.intents),
        )
        return False

    @staticmethod
    def _project_graph_signature(project: ProjectDetail) -> str:
        """Hash only current graph evidence; new evidence reopens a retry budget."""
        snapshot = {
            "facts": sorted((fact.id, fact.description) for fact in project.facts),
            "hints": sorted((hint.id, hint.content) for hint in project.hints),
            "intents": sorted((intent.id, intent.description, intent.to) for intent in project.intents),
        }
        encoded = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _failure_budget_blocked(self, project_id: str, task_type: str, intent_id: str | None, signature: str) -> bool:
        budgets = getattr(self, "_intent_failure_budgets", None)
        if budgets is None:
            budgets = self._intent_failure_budgets = {}
        key = (project_id, task_type, intent_id or "reason")
        current = budgets.get(key)
        if current is None:
            return False
        old_signature, count, retry_after = current
        if old_signature != signature:
            budgets.pop(key, None)
            self._retry_state_dirty = True
            self._persist_retry_state()
            return False
        now = time.time()
        if retry_after > now:
            return True
        if count >= INTENT_FAILURE_LIMIT:
            # One retry after the cooldown, then allow a fresh budget window.
            budgets[key] = (signature, 0, 0.0)
            self._retry_state_dirty = True
            self._persist_retry_state()
        return False

    def _record_failure_budget(self, project_id: str, task_type: str, intent_id: str | None, signature: str | None) -> None:
        if not signature:
            return
        budgets = getattr(self, "_intent_failure_budgets", None)
        if budgets is None:
            budgets = self._intent_failure_budgets = {}
        key = (project_id, task_type, intent_id or "reason")
        previous = budgets.get(key)
        count = previous[1] + 1 if previous and previous[0] == signature else 1
        retry_after = time.time() + INTENT_RETRY_COOLDOWN_SECONDS if count >= INTENT_FAILURE_LIMIT else 0.0
        budgets[key] = (signature, count, retry_after)
        self._retry_state_dirty = True

    def _next_task_attempt(self, project_id: str, task_type: str, intent_id: str | None, signature: str | None) -> int:
        if not signature:
            return 1
        attempts = getattr(self, "_task_attempts", None)
        if attempts is None:
            attempts = self._task_attempts = {}
        key = (project_id, task_type, intent_id or "reason")
        old_signature, count = attempts.get(key, (None, 0))
        count = count + 1 if old_signature == signature else 1
        attempts[key] = (signature, count)
        self._retry_state_dirty = True
        self._persist_retry_state()
        return count

    def _clear_failure_budget(self, project_id: str, task_type: str, intent_id: str | None) -> None:
        budgets = getattr(self, "_intent_failure_budgets", None)
        if budgets is not None:
            if budgets.pop((project_id, task_type, intent_id or "reason"), None) is not None:
                self._retry_state_dirty = True

    def _ensure_retry_state_loaded(self) -> bool:
        if getattr(self, "_retry_state_loaded", False):
            return True
        getter = getattr(getattr(self, "client", None), "get_retry_state", None)
        if getter is None:
            return False
        try:
            response = getter()
        except Exception as exc:  # noqa: BLE001 — persistence is best-effort
            self._log_changed("retry-state/load", logging.WARNING, "retry-state load failed error=%s", exc)
            return False
        data = getattr(response, "data", None)
        if not getattr(response, "ok", False) or not isinstance(data, dict):
            self._log_changed(
                "retry-state/load",
                logging.WARNING,
                "retry-state load failed status=%s; will retry without overwriting saved state",
                getattr(response, "status_code", 0),
            )
            return False
        entries = data.get("entries")
        if not isinstance(entries, list):
            self._log_changed("retry-state/load", logging.WARNING, "retry-state response has no entries list")
            return False

        try:
            snapshot = parse_retry_state_entries(entries)
        except (TypeError, ValueError, OverflowError) as exc:
            self._log_changed("retry-state/load", logging.WARNING, "retry-state response rejected error=%s", exc)
            return False

        self._intent_failure_budgets = snapshot.intent_failure_budgets
        self._task_attempts = snapshot.task_attempts
        self._failure_streaks = snapshot.failure_streaks
        self.worker_unhealthy_until = snapshot.worker_unhealthy_until
        self.worker_quota_error_until = snapshot.worker_quota_error_until
        self.worker_rejected_until = snapshot.worker_rejected_until
        self._retry_state_loaded = True
        self._retry_state_dirty = False
        self._clear_log_state("retry-state/load")
        LOG.info("restored dispatcher retry-state entries=%d", len(entries))
        return True

    def _retry_state_entries(self) -> list[dict]:
        return serialize_retry_state_entries(
            intent_failure_budgets=getattr(self, "_intent_failure_budgets", {}),
            task_attempts=getattr(self, "_task_attempts", {}),
            failure_streaks=getattr(self, "_failure_streaks", {}),
            worker_unhealthy_until=getattr(self, "worker_unhealthy_until", {}),
            worker_quota_error_until=getattr(self, "worker_quota_error_until", {}),
            worker_rejected_until=getattr(self, "worker_rejected_until", {}),
        )

    def _persist_retry_state(self) -> None:
        if not getattr(self, "_retry_state_loaded", False) or not getattr(self, "_retry_state_dirty", False):
            return
        setter = getattr(getattr(self, "client", None), "set_retry_state", None)
        if setter is None:
            return
        try:
            response = setter(self._retry_state_entries())
        except Exception as exc:  # noqa: BLE001 — task execution must not depend on state persistence
            self._log_changed("retry-state/save", logging.WARNING, "retry-state save failed error=%s", exc)
            return
        if getattr(response, "ok", False):
            self._retry_state_dirty = False
            self._clear_log_state("retry-state/save")
            return
        self._log_changed(
            "retry-state/save",
            logging.WARNING,
            "retry-state save failed status=%s; will retry",
            getattr(response, "status_code", 0),
        )

    def _sync_external_cooldown_resets(self) -> None:
        """Pick up manual operator cooldown resets from the server without restarting."""
        unhealthy = getattr(self, "worker_unhealthy_until", None) or {}
        quota = getattr(self, "worker_quota_error_until", None) or {}
        streaks = getattr(self, "_failure_streaks", None) or {}
        if not unhealthy and not quota and not streaks:
            return
        if not getattr(self, "_retry_state_loaded", False) or getattr(self, "_retry_state_dirty", False):
            return
        getter = getattr(getattr(self, "client", None), "get_retry_state", None)
        if getter is None:
            return
        try:
            response = getter()
        except Exception:  # noqa: BLE001 — best-effort sync
            return
        data = getattr(response, "data", None)
        if not getattr(response, "ok", False) or not isinstance(data, dict):
            return
        entries = data.get("entries")
        if not isinstance(entries, list):
            return
        try:
            snapshot = parse_retry_state_entries(entries)
        except (TypeError, ValueError, OverflowError):
            return

        cleared: set[str] = set()
        for worker_name in list(unhealthy):
            if worker_name not in snapshot.worker_unhealthy_until:
                unhealthy.pop(worker_name, None)
                cleared.add(worker_name)
        for worker_name in list(quota):
            if worker_name not in snapshot.worker_quota_error_until:
                quota.pop(worker_name, None)
                cleared.add(worker_name)
        for worker_name in list(streaks):
            if worker_name not in snapshot.failure_streaks:
                streaks.pop(worker_name, None)
                cleared.add(worker_name)
        rejected = getattr(self, "worker_rejected_until", None) or {}
        for rej_key in list(rejected):
            if rej_key not in snapshot.worker_rejected_until:
                rejected.pop(rej_key, None)
        if cleared:
            self._startup_retry_after = 0.0
            LOG.info("cleared worker cooldown via server reset workers=%s", sorted(cleared))

    @staticmethod
    def _safe_error_summary(exc: Exception) -> str:
        summary = " ".join(str(exc).split())
        for pattern in _SECRET_PATTERNS:
            summary = pattern.sub(lambda match: (match.group(1) if match.lastindex else "") + "[REDACTED]", summary)
        return summary[:ERROR_SUMMARY_LIMIT]

    def _dispatch_initial_project(self, project: ProjectDetail) -> bool:
        intent = self._get_bootstrap_intent(project)
        if intent is None:
            intent = self._create_bootstrap_intent(project.project.id)
            if intent is None:
                return False
        if self._project_has_running_bootstrap(project.project.id):
            self._log_changed(
                f"project:{project.project.id}:skip:bootstrap_running",
                logging.DEBUG,
                "skip bootstrap project=%s because bootstrap task is already running locally",
                project.project.id,
            )
            return False
        if intent.worker is not None:
            self._log_changed(
                f"project:{project.project.id}:skip:bootstrap_claimed",
                logging.DEBUG,
                "skip bootstrap project=%s because bootstrap intent=%s is already claimed by %s",
                project.project.id,
                intent.id,
                intent.worker,
            )
            return False
        return self._dispatch_bootstrap(project, intent)

    def _dispatch_reason(self, project: ProjectDetail, export_yaml: str, trigger: str) -> bool:
        graph_signature = self._project_graph_signature(project)
        if self._failure_budget_blocked(project.project.id, "reason", None, graph_signature):
            return False
        selection = self._select_worker(project.project.id, "reason", project.project.category)
        worker = selection.worker
        if worker is None:
            self._log_changed(
                f"project:{project.project.id}:worker:reason",
                logging.INFO,
                "no worker available for reason project=%s blocked_busy=%s blocked_unhealthy=%s blocked_rejected=%s",
                project.project.id,
                selection.blocked_busy,
                selection.blocked_unhealthy,
                selection.blocked_rejected,
            )
            return False
        self._clear_log_state(f"project:{project.project.id}:worker:reason")
        claim = self.client.claim_reason(project.project.id, worker.name, trigger)
        if claim.status_code in (403, 409):
            level = logging.INFO if claim.status_code == 403 else logging.WARNING
            LOG.log(
                level,
                "reason claim failed project=%s worker=%s status=%s",
                project.project.id,
                worker.name,
                claim.status_code,
            )
            return False
        if not claim.ok:
            LOG.warning(
                "reason claim failed project=%s worker=%s status=%s",
                project.project.id,
                worker.name,
                claim.status_code,
            )
            return False
        try:
            future = self.executor.submit(
                run_reason_task,
                self.config,
                self.client,
                self.container_manager,
                project,
                export_yaml,
                worker,
                cancellation := TaskCancellation(),
            )
        except Exception:
            LOG.exception("failed to submit reason task project=%s worker=%s", project.project.id, worker.name)
            self._best_effort_release_reason(project.project.id, worker.name)
            return False
        self.futures[future] = RunningTask(
            project.project.id,
            "reason",
            worker.name,
            cancellation,
            intent_id=None,
            fact_count=len(project.facts),
            hint_count=len(project.hints),
            open_intent_count=self._project_open_intent_count(project),
            graph_signature=self._project_graph_signature(project),
        )
        attempt = self._next_task_attempt(project.project.id, "reason", None, self._project_graph_signature(project))
        self.runtime_project_ids.add(project.project.id)
        self._clear_project_log_state(project.project.id)
        LOG.info("dispatched reason project=%s worker=%s trigger=%s", project.project.id, worker.name, trigger)
        self._report_event(
            "task.dispatched",
            project.project.id,
            {"task_type": "reason", "worker": worker.name, "trigger": trigger, "attempt": attempt},
        )
        return True

    def _dispatch_bootstrap(self, project: ProjectDetail, intent: Intent) -> bool:
        graph_signature = self._project_graph_signature(project)
        if self._failure_budget_blocked(project.project.id, "bootstrap", intent.id, graph_signature):
            return False
        selection = self._select_worker(project.project.id, "bootstrap", project.project.category)
        worker = selection.worker
        if worker is None:
            self._log_changed(
                f"project:{project.project.id}:worker:bootstrap",
                logging.INFO,
                "no worker available for bootstrap project=%s intent=%s blocked_busy=%s blocked_unhealthy=%s blocked_rejected=%s",
                project.project.id,
                intent.id,
                selection.blocked_busy,
                selection.blocked_unhealthy,
                selection.blocked_rejected,
            )
            return False
        self._clear_log_state(f"project:{project.project.id}:worker:bootstrap")
        claim = self.client.heartbeat(project.project.id, intent.id, worker.name)
        if claim.status_code in (403, 409):
            level = logging.INFO if claim.status_code == 403 else logging.WARNING
            LOG.log(
                level,
                "bootstrap claim failed project=%s intent=%s worker=%s status=%s",
                project.project.id,
                intent.id,
                worker.name,
                claim.status_code,
            )
            return False
        if not claim.ok:
            LOG.warning(
                "bootstrap claim failed project=%s intent=%s worker=%s status=%s",
                project.project.id,
                intent.id,
                worker.name,
                claim.status_code,
            )
            return False
        try:
            future = self.executor.submit(
                run_bootstrap_task,
                self.config,
                self.client,
                self.container_manager,
                project,
                intent,
                worker,
                cancellation := TaskCancellation(),
            )
        except Exception:
            LOG.exception("failed to submit bootstrap task project=%s intent=%s worker=%s", project.project.id, intent.id, worker.name)
            self._best_effort_release(project.project.id, intent.id, worker.name)
            return False
        self.futures[future] = RunningTask(
            project.project.id,
            "bootstrap",
            worker.name,
            cancellation,
            intent_id=intent.id,
            graph_signature=graph_signature,
        )
        attempt = self._next_task_attempt(project.project.id, "bootstrap", intent.id, graph_signature)
        self.runtime_project_ids.add(project.project.id)
        self._clear_project_log_state(project.project.id)
        LOG.info("dispatched bootstrap project=%s intent=%s worker=%s", project.project.id, intent.id, worker.name)
        self._report_event(
            "task.dispatched",
            project.project.id,
            {"task_type": "bootstrap", "worker": worker.name, "intent_id": intent.id, "attempt": attempt},
        )
        return True

    def _dispatch_explore(self, project: ProjectDetail, export_yaml: str, intent: Intent) -> bool:
        graph_signature = self._project_graph_signature(project)
        if self._failure_budget_blocked(project.project.id, "explore", intent.id, graph_signature):
            return False
        selection = self._select_worker(project.project.id, "explore", project.project.category)
        worker = selection.worker
        if worker is None:
            self._log_changed(
                f"project:{project.project.id}:worker:explore",
                logging.INFO,
                "no worker available for explore project=%s intent=%s blocked_busy=%s blocked_unhealthy=%s blocked_rejected=%s",
                project.project.id,
                intent.id,
                selection.blocked_busy,
                selection.blocked_unhealthy,
                selection.blocked_rejected,
            )
            return False
        self._clear_log_state(f"project:{project.project.id}:worker:explore")
        claim = self.client.heartbeat(project.project.id, intent.id, worker.name)
        if claim.status_code in (403, 409):
            level = logging.INFO if claim.status_code == 403 else logging.WARNING
            LOG.log(
                level,
                "explore claim failed project=%s intent=%s worker=%s status=%s",
                project.project.id,
                intent.id,
                worker.name,
                claim.status_code,
            )
            return False
        if not claim.ok:
            LOG.warning(
                "explore claim failed project=%s intent=%s worker=%s status=%s",
                project.project.id,
                intent.id,
                worker.name,
                claim.status_code,
            )
            return False
        try:
            future = self.executor.submit(
                run_explore_task,
                self.config,
                self.client,
                self.container_manager,
                project,
                export_yaml,
                intent,
                worker,
                cancellation := TaskCancellation(),
            )
        except Exception:
            LOG.exception("failed to submit explore task project=%s intent=%s worker=%s", project.project.id, intent.id, worker.name)
            self._best_effort_release(project.project.id, intent.id, worker.name)
            return False
        self.futures[future] = RunningTask(
            project.project.id,
            "explore",
            worker.name,
            cancellation,
            intent_id=intent.id,
            graph_signature=self._project_graph_signature(project),
        )
        attempt = self._next_task_attempt(project.project.id, "explore", intent.id, self._project_graph_signature(project))
        self.runtime_project_ids.add(project.project.id)
        self._clear_project_log_state(project.project.id)
        LOG.info("dispatched explore project=%s intent=%s worker=%s", project.project.id, intent.id, worker.name)
        self._report_event(
            "task.dispatched",
            project.project.id,
            {"task_type": "explore", "worker": worker.name, "intent_id": intent.id, "attempt": attempt},
        )
        return True

    def _select_worker(self, project_id: str, task_type: str, category: str | None = None) -> WorkerSelection:
        now = time.time()
        candidates: list[WorkerConfig] = []
        blocked_busy: list[str] = []
        blocked_unhealthy: list[str] = []
        blocked_rejected: list[str] = []
        blocked_task_type: list[str] = []
        running_counts = self._worker_counts()
        for worker in self.config.workers:
            if task_type not in worker.task_types:
                blocked_task_type.append(worker.name)
                continue
            running = running_counts.get(worker.name, 0)
            if running >= worker.max_running:
                blocked_busy.append(f"{worker.name}({running}/{worker.max_running})")
                continue
            unhealthy_until = self.worker_unhealthy_until.get(worker.name, 0)
            if unhealthy_until > now:
                blocked_unhealthy.append(f"{worker.name}({unhealthy_until - now:.1f}s)")
                continue
            rejected_until = self.worker_rejected_until.get((project_id, task_type, worker.name), 0)
            if rejected_until > now:
                blocked_rejected.append(f"{worker.name}({rejected_until - now:.1f}s)")
                continue
            candidates.append(worker)
        if not candidates:
            # 全场因 unhealthy 隔离而空转（busy/rejected/task_type 不算：
            # busy 是正常负载，rejected 是项目级拒绝）。这种状态每 tick
            # 都可能发生，靠时间节流压频。
            if blocked_unhealthy and not blocked_busy and not blocked_rejected:
                config = getattr(self, "config", None)
                eligible_count = sum(
                    task_type in worker.task_types
                    for worker in (config.workers if config is not None else [])
                )
                if eligible_count and len(blocked_unhealthy) >= eligible_count:
                    self._report_infra_alert(
                        f"All {eligible_count} {task_type}-eligible workers are unhealthy "
                        f"({', '.join(blocked_unhealthy)})"
                    )
            LOG.debug(
                "worker selection project=%s task=%s no candidates blocked_busy=%s blocked_unhealthy=%s blocked_rejected=%s blocked_task_type=%s",
                project_id,
                task_type,
                blocked_busy,
                blocked_unhealthy,
                blocked_rejected,
                blocked_task_type,
            )
            return WorkerSelection(
                worker=None,
                blocked_busy=blocked_busy,
                blocked_unhealthy=blocked_unhealthy,
                blocked_rejected=blocked_rejected,
                blocked_task_type=blocked_task_type,
            )
        avoid_workers: set[str] | None = None
        if task_type == "reason":
            rotate_set = getattr(self, "_project_rotate_reason", None)
            last_map = getattr(self, "_project_last_reason_worker", None)
            if rotate_set and project_id in rotate_set and last_map:
                last_worker = last_map.get(project_id)
                if last_worker:
                    avoid_workers = {last_worker}
        ordered = choose_worker(
            candidates, running_counts, category, avoid_workers=avoid_workers
        )
        if task_type == "reason" and ordered:
            last_map = getattr(self, "_project_last_reason_worker", None)
            if last_map is None:
                last_map = {}
                self._project_last_reason_worker = last_map
            rotate_set = getattr(self, "_project_rotate_reason", None)
            if (
                rotate_set is not None
                and project_id in rotate_set
                and ordered[0].name != last_map.get(project_id)
            ):
                LOG.info(
                    "cross-model reason rotation project=%s previous=%s next=%s",
                    project_id,
                    last_map.get(project_id),
                    ordered[0].name,
                )
                rotate_set.discard(project_id)
            last_map[project_id] = ordered[0].name
        LOG.debug(
            "worker selection project=%s task=%s candidates=%s blocked_busy=%s blocked_unhealthy=%s blocked_rejected=%s blocked_task_type=%s chosen=%s",
            project_id,
            task_type,
            [f"{worker.name}({running_counts.get(worker.name, 0)}/{worker.max_running},p{worker.priority})" for worker in candidates],
            blocked_busy,
            blocked_unhealthy,
            blocked_rejected,
            blocked_task_type,
            ordered[0].name if ordered else None,
        )
        return WorkerSelection(
            worker=ordered[0] if ordered else None,
            blocked_busy=blocked_busy,
            blocked_unhealthy=blocked_unhealthy,
            blocked_rejected=blocked_rejected,
            blocked_task_type=blocked_task_type,
        )

    def _worker_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for task in self.futures.values():
            counts[task.worker_name] = counts.get(task.worker_name, 0) + 1
        return counts

    def _project_running_task_count(self, project_id: str) -> int:
        return sum(1 for task in getattr(self, "futures", {}).values() if task.project_id == project_id)

    def _project_running_task_summary(self, project_id: str) -> list[str]:
        summary: list[str] = []
        for task in self.futures.values():
            if task.project_id != project_id:
                continue
            if task.intent_id is None:
                summary.append(f"{task.task_type}:{task.worker_name}")
            else:
                summary.append(f"{task.task_type}:{task.worker_name}:{task.intent_id}")
        summary.sort()
        return summary

    def _project_has_running_bootstrap(self, project_id: str) -> bool:
        return any(task.project_id == project_id and task.task_type == "bootstrap" for task in self.futures.values())

    def _project_running_explore_intents(self, project_id: str) -> set[str]:
        return {
            task.intent_id
            for task in self.futures.values()
            if task.project_id == project_id and task.task_type == "explore" and task.intent_id is not None
        }

    def _running_project_count(self, summaries: list[ProjectSummary]) -> int:
        active_ids = {summary.id for summary in summaries if summary.status == "active"}
        return len(self.runtime_project_ids & active_ids)

    def _project_open_intent_count(self, project: ProjectDetail) -> int:
        return sum(1 for intent in project.intents if intent.to is None)

    def _is_bootstrap_intent(self, intent: Intent) -> bool:
        return (
            intent.description == BOOTSTRAP_INTENT_DESCRIPTION
            and intent.creator == BOOTSTRAP_INTENT_CREATOR
            and intent.from_ == ["origin"]
            and intent.to is None
        )

    def _get_bootstrap_intent(self, project: ProjectDetail) -> Intent | None:
        intents = [intent for intent in project.intents if self._is_bootstrap_intent(intent)]
        if not intents:
            return None
        if len(intents) > 1:
            LOG.warning("project has multiple bootstrap intents project=%s intents=%s", project.project.id, [intent.id for intent in intents])
        intents.sort(key=lambda intent: (intent.worker is not None, intent.created_at, intent.id))
        return intents[0]

    def _is_initial_project(self, project: ProjectDetail) -> bool:
        fact_ids = {fact.id for fact in project.facts}
        if fact_ids != {"origin", "goal"} or len(project.facts) != 2:
            return False
        if not project.intents:
            return True
        return all(self._is_bootstrap_intent(intent) for intent in project.intents)

    def _project_requires_bootstrap(self, project: ProjectDetail) -> bool:
        if not project.project.bootstrap_enabled:
            return False
        if self._get_bootstrap_intent(project) is not None:
            return True
        return any("bootstrap" in worker.task_types for worker in self.config.workers)

    def _create_bootstrap_intent(self, project_id: str) -> Intent | None:
        response = self.client.create_intent(
            project_id,
            ["origin"],
            BOOTSTRAP_INTENT_DESCRIPTION,
            BOOTSTRAP_INTENT_CREATOR,
        )
        if response.status_code == 403:
            LOG.info("project became inactive before bootstrap intent create project=%s", project_id)
            return None
        if not response.ok:
            LOG.warning(
                "bootstrap intent write failed project=%s status=%s body=%s",
                project_id,
                response.status_code,
                response.text,
            )
            return None
        if not isinstance(response.data, dict):
            LOG.warning("bootstrap intent create returned empty body project=%s", project_id)
            return None
        intent = Intent.model_validate(response.data)
        LOG.info("created bootstrap intent project=%s intent=%s", project_id, intent.id)
        return intent

    def _reason_trigger(self, project: ProjectDetail) -> str | None:
        open_intent_count = self._project_open_intent_count(project)
        checkpoint = self.reason_checkpoints.get(project.project.id)
        if checkpoint is None:
            return "initial"
        changes: list[str] = []
        if len(project.facts) > checkpoint.fact_count:
            changes.append(f"facts:{checkpoint.fact_count}->{len(project.facts)}")
        if len(project.hints) > checkpoint.hint_count:
            new_hints = [
                h for h in project.hints[checkpoint.hint_count :]
                if not h.content.startswith("[budget-guard]")
            ]
            if new_hints:
                changes.append(f"hints:{checkpoint.hint_count}->{len(project.hints)}")
                if any(
                    h.creator == "stagnation-watchdog"
                    or h.content.startswith(("[操作员反馈]", "[操作员剪枝]"))
                    for h in new_hints
                ):
                    rotate_set = getattr(self, "_project_rotate_reason", None)
                    if rotate_set is None:
                        rotate_set = set()
                        self._project_rotate_reason = rotate_set
                    rotate_set.add(project.project.id)
        if checkpoint.open_intent_count > 0 and open_intent_count == 0:
            changes.append(f"open_intents:{checkpoint.open_intent_count}->0")
        if not changes:
            return None
        return ",".join(changes)

    def _reap_futures(self) -> None:
        done = [future for future in self.futures if future.done()]
        for future in done:
            task = self.futures.pop(future)
            error_info: dict[str, str] = {}
            try:
                try:
                    outcome = future.result()
                except Exception as exc:
                    LOG.error(
                        "task crashed project=%s task=%s worker=%s error_type=%s error=%s",
                        task.project_id,
                        task.task_type,
                        task.worker_name,
                        type(exc).__name__,
                        self._safe_error_summary(exc),
                    )
                    # A raised exception must follow the same quarantine path as
                    # an explicit failure; otherwise the next tick retries forever.
                    outcome = "crashed"
                    error_info = {
                        "error_type": type(exc).__name__,
                        "error_summary": self._safe_error_summary(exc),
                    }
                    if task.task_type != "reason" and task.intent_id is not None:
                        try:
                            self._best_effort_release(task.project_id, task.intent_id, task.worker_name)
                        except Exception as release_error:
                            LOG.warning(
                                "failed to release crashed task project=%s intent=%s error=%s",
                                task.project_id,
                                task.intent_id,
                                self._safe_error_summary(release_error),
                            )
                # 事件里只留基础 outcome（unhealthy:402 → unhealthy）：
                # 下游 worker.failing 连击检测用精确集合匹配，带状态码后缀
                # 会被当成非失败而断流。状态码只在本函数内用于隔离分级。
                event_outcome = outcome.split(":", 1)[0]
                if event_outcome in ("failed", "timeout", "unhealthy", "crashed"):
                    rotate_set = getattr(self, "_project_rotate_reason", None)
                    if rotate_set is None:
                        rotate_set = set()
                        self._project_rotate_reason = rotate_set
                    rotate_set.add(task.project_id)
                attempt_key = (task.project_id, task.task_type, task.intent_id or "reason")
                attempts = getattr(self, "_task_attempts", {})
                finished_payload = {
                    "task_type": task.task_type,
                    "worker": task.worker_name,
                    "intent_id": task.intent_id,
                    "outcome": event_outcome,
                    "attempt": attempts.get(attempt_key, (task.graph_signature, 1))[1],
                    **({"failure_source": "future_exception"} if error_info else ({"failure_source": "task_return"} if event_outcome in {"failed", "crashed"} else {})),
                    **error_info,
                }
                try:
                    self._report_event("task.finished", task.project_id, finished_payload)
                except Exception:  # noqa: BLE001 — event transport must not skip local backoff state
                    LOG.warning("failed to persist task.finished event project=%s task=%s", task.project_id, task.task_type)
                if outcome == "cancelled":
                    LOG.info(
                        "task cancelled project=%s task=%s worker=%s",
                        task.project_id,
                        task.task_type,
                        task.worker_name,
                    )
                elif event_outcome != "success":
                    LOG.warning(
                        "task finished project=%s task=%s worker=%s outcome=%s",
                        task.project_id,
                        task.task_type,
                        task.worker_name,
                        event_outcome,
                    )
                self._clear_project_log_state(task.project_id)
                # 连续 failed 退避（failed/crashed 没有天然隔离窗口，见常量注释）。
                # getattr 兜底：测试等路径可能绕过 __init__ 构造 loop。
                if not hasattr(self, "_failure_streaks"):
                    self._failure_streaks = {}
                if outcome in ("failed", "crashed"):
                    self._record_failure_budget(
                        task.project_id,
                        task.task_type,
                        task.intent_id,
                        task.graph_signature,
                    )
                    streak = self._failure_streaks.get(task.worker_name, 0) + 1
                    self._failure_streaks[task.worker_name] = streak
                    if streak >= FAIL_STREAK_BACKOFF_AFTER:
                        self.worker_unhealthy_until[task.worker_name] = max(
                            self.worker_unhealthy_until.get(task.worker_name, 0),
                            time.time() + FAIL_STREAK_BACKOFF_SECONDS,
                        )
                        LOG.error(
                            "worker failing streak worker=%s streak=%d backoff=%.0fs",
                            task.worker_name,
                            streak,
                            FAIL_STREAK_BACKOFF_SECONDS,
                        )
                elif outcome == "success":
                    self._failure_streaks.pop(task.worker_name, None)
                    self._clear_failure_budget(task.project_id, task.task_type, task.intent_id)
                if outcome == "unhealthy" or outcome.startswith("unhealthy:"):
                    # 健康检查失败常见于中转站限流（30 RPM 窗口只有 1 分钟）或
                    # 网络抖动，worker 本身没坏。隔离期比窗口长很多时，单 worker
                    # 部署会全场停摆 5 分钟（真实事故 2026-11-10：唯一 worker 被
                    # 429/SSL 掐断误判，三题排队干等 300s）。折中：任务结束还能
                    # 立即重试探测，隔离 60s 只跳过当前 tick。
                    retry_after_seconds = UNHEALTHY_RETRY_AFTER_SECONDS
                    # getattr 兜底：测试路径可能绕过 __init__，config 缺失时按多 worker 处理
                    config = getattr(self, "config", None)
                    if config is not None:
                        enabled_names = [w.name for w in config.workers]
                        if enabled_names == [task.worker_name]:
                            retry_after_seconds = UNHEALTHY_RETRY_AFTER_SINGLE_WORKER_SECONDS
                    # 欠费/鉴权类错误（任务带状态码回报，402/401/403）：
                    # 不是抖动，短隔离只会每 60s 重烧一轮探测（deepseek 欠费
                    # 事故 2026-11-18）。长隔离 30 分钟等人工处理；唯一 worker
                    # 场景减半到 10 分钟，保底留一点自动重试的机会。
                    quota_error = outcome.startswith("unhealthy:")
                    if quota_error:
                        status_code = outcome.split(":", 1)[1]
                        retry_after_seconds = QUOTA_ERROR_ISOLATION_SECONDS
                        if config is not None and [w.name for w in config.workers] == [task.worker_name]:
                            retry_after_seconds = QUOTA_ERROR_ISOLATION_SECONDS // 3
                        now = time.time()
                        quota_error_until = getattr(self, "worker_quota_error_until", None)
                        if quota_error_until is None:
                            quota_error_until = self.worker_quota_error_until = {}
                        already_reported = quota_error_until.get(task.worker_name, 0) > now
                        quota_error_until[task.worker_name] = max(
                            quota_error_until.get(task.worker_name, 0),
                            now + retry_after_seconds,
                        )
                        self.worker_unhealthy_until[task.worker_name] = max(
                            self.worker_unhealthy_until.get(task.worker_name, 0),
                            now + retry_after_seconds,
                        )
                        if not already_reported:
                            try:
                                delivered = self._report_event(
                                    "worker.quota_error",
                                    task.project_id,
                                    {
                                        "worker": task.worker_name,
                                        "status": status_code,
                                        "isolation_seconds": retry_after_seconds,
                                        "task_type": task.task_type,
                                    },
                                )
                            except Exception:  # noqa: BLE001 —告警失败不影响调度
                                delivered = False
                            quota_error_until[task.worker_name] = now + (
                                retry_after_seconds if delivered else INFRA_ALERT_RETRY_SECONDS
                            )
                    else:
                        self.worker_unhealthy_until[task.worker_name] = max(
                            self.worker_unhealthy_until.get(task.worker_name, 0),
                            time.time() + retry_after_seconds,
                        )
                    LOG.warning(
                        "worker marked unhealthy worker=%s kind=%s retry_after=%.0fs",
                        task.worker_name,
                        "quota/auth" if quota_error else "transient",
                        retry_after_seconds,
                    )
                elif outcome == "success":
                    # Cancellation/rejection is not proof of recovery. A parallel
                    # task must not erase quarantine set by a failing sibling.
                    self.worker_unhealthy_until.pop(task.worker_name, None)
                rejection_key = (task.project_id, task.task_type, task.worker_name)
                if outcome == "rejected":
                    retry_after_seconds = REJECTED_RETRY_AFTER_SECONDS
                    self.worker_rejected_until[rejection_key] = time.time() + retry_after_seconds
                    LOG.info(
                        "worker marked rejected project=%s task=%s worker=%s retry_after=%.0fs",
                        task.project_id,
                        task.task_type,
                        task.worker_name,
                        retry_after_seconds,
                    )
                else:
                    self.worker_rejected_until.pop(rejection_key, None)
                if outcome == "success" and task.task_type == "reason":
                    assert task.fact_count is not None
                    assert task.hint_count is not None
                    assert task.open_intent_count is not None
                    self.reason_checkpoints[task.project_id] = ReasonCheckpoint(
                        fact_count=task.fact_count,
                        hint_count=task.hint_count,
                        open_intent_count=task.open_intent_count,
                    )
                    LOG.debug(
                        "reason checkpoint updated project=%s facts=%s hints=%s open_intents=%s",
                        task.project_id,
                        task.fact_count,
                        task.hint_count,
                        task.open_intent_count,
                    )
                self._retry_state_dirty = True
                self._persist_retry_state()
            except Exception:
                LOG.exception("task crashed project=%s task=%s worker=%s", task.project_id, task.task_type, task.worker_name)
                self._retry_state_dirty = True
                self._persist_retry_state()
                self._report_event(
                    "task.finished",
                    task.project_id,
                    {
                        "task_type": task.task_type,
                        "worker": task.worker_name,
                        "intent_id": task.intent_id,
                        "outcome": "crashed",
                    },
                )

    def _cleanup_completed_containers(self, summaries: list[ProjectSummary]) -> None:
        for summary in summaries:
            if summary.status != "completed":
                continue
            if self._project_running_task_count(summary.id):
                continue  # Task finalizers still need the workspace to upload evidence.
            if self._inactive_cleanup_done.get(summary.id) == summary.status:
                continue
            container_name = self.container_manager.container_name(summary.id)
            if container_name in self._cleanup_pending:
                continue
            if not self.container_manager.needs_completed_cleanup(summary.id):
                self._inactive_cleanup_done[summary.id] = summary.status
                continue
            future = self.cleanup_executor.submit(self.container_manager.cleanup_completed, summary.id)
            self.cleanup_futures[future] = (container_name, summary.id, summary.status)
            self._cleanup_pending.add(container_name)

    def _cleanup_stopped_containers(self, summaries: list[ProjectSummary]) -> None:
        for summary in summaries:
            if summary.status != "stopped":
                continue
            if self._project_running_task_count(summary.id):
                continue
            if self._inactive_cleanup_done.get(summary.id) == summary.status:
                continue
            container_name = self.container_manager.container_name(summary.id)
            if container_name in self._cleanup_pending:
                continue
            if not self.container_manager.needs_stopped_cleanup(summary.id):
                self._inactive_cleanup_done[summary.id] = summary.status
                continue
            future = self.cleanup_executor.submit(self.container_manager.cleanup_stopped, summary.id)
            self.cleanup_futures[future] = (container_name, summary.id, summary.status)
            self._cleanup_pending.add(container_name)

    def _queue_container_cleanups(self, summaries: list[ProjectSummary]) -> None:
        self._cleanup_completed_containers(summaries)
        self._cleanup_stopped_containers(summaries)

    def _process_cleanup_requests(self, summaries: list[ProjectSummary]) -> None:
        """Consume container cleanup requests the server queued for us.

        The server emits ``container.cleanup_requested`` when a solved challenge's
        writeup lands or the user hits the manual delete button; we force-remove
        the worker container. First round only fast-forwards the cursor so a
        dispatcher restart doesn't replay historical requests. Requests for active
        projects or projects with task finalizers are retained until they are idle.
        Advancing the event cursor must not lose a deferred cleanup request."""
        deferred = getattr(self, "_deferred_cleanup_requests", None)
        if deferred is None:
            deferred = self._deferred_cleanup_requests = {}
        try:
            if self._cleanup_request_cursor is None:
                latest = self.client.get_events(latest=True, limit=1)
                self._cleanup_request_cursor = int(latest[-1]["id"]) if latest else 0
                return
            events = self.client.get_events(
                since_id=self._cleanup_request_cursor,
                include_kind="container.cleanup_requested",
            )
        except requests.RequestException:
            events = []  # Previously received requests can still become eligible.
        for event in events:
            self._cleanup_request_cursor = max(self._cleanup_request_cursor, int(event["id"]))
            payload = event.get("payload") or {}
            # record_event 把 project_id 放在事件顶层；payload 里只有 reason。
            project_id = event.get("project_id") or payload.get("project_id")
            if not project_id:
                continue
            deferred[project_id] = event

        active = {summary.id for summary in summaries if summary.status == "active"}
        for project_id, event in list(deferred.items()):
            if self._project_running_task_count(project_id):
                continue
            payload = event.get("payload") or {}
            cfg = getattr(self, "config", None) or getattr(self, "_config", None)
            container_cfg = getattr(cfg, "container", None)
            if (
                payload.get("reason") == "writeup_done"
                and container_cfg is not None
                and getattr(container_cfg, "completed_action", None) == "stop"
            ):
                deferred.pop(project_id, None)
                continue
            if project_id in active:
                # summaries 可能是删题前缓存的旧状态；反查一次，项目已不存在
                # （404）说明是删题级联清理，照删，别把请求吞掉。
                try:
                    self.client.get_project(project_id)
                except requests.HTTPError as exc:
                    if exc.response is not None and exc.response.status_code == 404:
                        active.discard(project_id)
                    # 非 404（server 抖动等）按「项目仍在」处理，跳过等下轮
                if project_id in active:
                    LOG.warning(
                        "defer container cleanup request, project busy project=%s", project_id
                    )
                    continue
            container_name = self.container_manager.container_name(project_id)
            if container_name in self._cleanup_pending:
                continue
            LOG.info(
                "container cleanup requested project=%s container=%s reason=%s",
                project_id,
                container_name,
                payload.get("reason"),
            )
            future = self.cleanup_executor.submit(
                self.container_manager.cleanup_orphan, container_name
            )
            self.cleanup_futures[future] = (container_name, project_id, "cleanup_request")
            self._cleanup_pending.add(container_name)

    def _reap_cleanup_futures(self) -> None:
        done = [future for future in self.cleanup_futures if future.done()]
        for future in done:
            name, project_id, target_status = self.cleanup_futures.pop(future)
            self._cleanup_pending.discard(name)
            try:
                success = future.result()
                if success and project_id is not None and target_status == "cleanup_request":
                    getattr(self, "_deferred_cleanup_requests", {}).pop(project_id, None)
                if success and project_id is not None and target_status in ("completed", "stopped"):
                    self._inactive_cleanup_done[project_id] = target_status
                elif project_id is not None:
                    self._inactive_cleanup_done.pop(project_id, None)
            except Exception:
                if project_id is not None:
                    self._inactive_cleanup_done.pop(project_id, None)
                LOG.exception("container cleanup failed container=%s", name)

    def _refresh_runtime_projects(self, summaries: list[ProjectSummary]) -> None:
        active_ids = {summary.id for summary in summaries if summary.status == "active"}
        self.runtime_project_ids.intersection_update(active_ids)
        inactive_status_by_id = {summary.id: summary.status for summary in summaries if summary.status != "active"}
        for project_id, status in list(self._inactive_cleanup_done.items()):
            current_status = inactive_status_by_id.get(project_id)
            if current_status != status:
                self._inactive_cleanup_done.pop(project_id, None)

    def _cancel_inactive_tasks(self, summaries: list[ProjectSummary]) -> None:
        status_by_project = {summary.id: summary.status for summary in summaries}
        for task in self.futures.values():
            status = status_by_project.get(task.project_id, "deleted")
            if status != "active" and task.cancellation.cancel(status):
                LOG.info(
                    "cancelling running task for inactive project project=%s task=%s worker=%s status=%s",
                    task.project_id,
                    task.task_type,
                    task.worker_name,
                    status,
                )

    def _initialize_reason_checkpoints(self, summaries: list[ProjectSummary]) -> None:
        for summary in summaries:
            if summary.status != "active":
                continue
            if summary.id in self.reason_checkpoints:
                continue
            open_intent_count = summary.working_intent_count + summary.unclaimed_intent_count
            if open_intent_count == 0:
                continue
            self.reason_checkpoints[summary.id] = ReasonCheckpoint(
                fact_count=summary.fact_count,
                hint_count=summary.hint_count,
                open_intent_count=open_intent_count,
            )
            LOG.debug(
                "reason checkpoint initialized project=%s facts=%s hints=%s open_intents=%s",
                summary.id,
                summary.fact_count,
                summary.hint_count,
                open_intent_count,
            )

    def _best_effort_release(self, project_id: str, intent_id: str, worker_name: str) -> None:
        response = self.client.release(project_id, intent_id, worker_name)
        if not response.ok and response.status_code not in (403, 409):
            LOG.warning("release failed project=%s intent=%s worker=%s status=%s", project_id, intent_id, worker_name, response.status_code)

    def _best_effort_release_reason(self, project_id: str, worker_name: str) -> None:
        response = self.client.release_reason(project_id, worker_name)
        if not response.ok and response.status_code not in (403, 409):
            LOG.warning("reason release failed project=%s worker=%s status=%s", project_id, worker_name, response.status_code)

    def _log_changed(self, scope: str, level: int, message: str, *args: object) -> None:
        state = (level, message, args)
        if self._log_state.get(scope) == state:
            return
        self._log_state[scope] = state
        LOG.log(level, message, *args)

    def _clear_log_state(self, scope: str) -> None:
        self._log_state.pop(scope, None)

    def _clear_project_log_state(self, project_id: str) -> None:
        prefix = f"project:{project_id}:"
        for scope in list(self._log_state):
            if scope.startswith(prefix):
                self._log_state.pop(scope, None)

    def _fetch_remote_config(self) -> DispatchConfig | None:
        result = self.client.get_dispatch_config()
        if not result.ok or not isinstance(result.data, dict):
            LOG.warning("dispatch config fetch failed server=%s status=%s", self.server_url, result.status_code)
            return None
        try:
            return DispatchConfig.from_payload({**result.data, "server": self.server_url})
        except Exception as exc:
            LOG.warning("dispatch config rejected server=%s error=%s", self.server_url, exc)
            return None

    def _ensure_container_manager(self) -> bool:
        """Container 模式下 Docker 守护进程可能尚未启动（如等待 Docker Desktop）。

        local 模式直接放行；container 模式若初始化失败则保持 None 并每 tick 重试，
        去重告警避免刷屏，恢复后清除告警状态。
        已初始化的 manager 也要 ping：Docker Desktop 可能在运行中途退出
        （Windows npipe 抛 pywintypes.error，任务路径接不住），此时丢弃
        manager 走与启动时相同的等待重试路径。
        """
        if self.config.runtime.execution == "local":
            return True
        if self.container_manager is not None:
            if self.container_manager.ping():
                return True
            self._log_changed(
                "docker-unavailable",
                logging.WARNING,
                "docker daemon lost mid-run, dropping container backend and retrying",
            )
            self._report_infra_alert("docker daemon 掉线（运行中断连），容器任务全部暂停")
            try:
                self.container_manager.close()
            except Exception:  # noqa: BLE001 — 传输已死，close 失败无所谓
                pass
            self.container_manager = None
            return False
        try:
            self.container_manager = ContainerManager(self.config.container)  # type: ignore[arg-type]
        except DockerException as exc:
            self._log_changed(
                "docker-unavailable",
                logging.WARNING,
                "docker daemon unavailable, waiting before retrying error=%s",
                exc,
            )
            self._report_infra_alert("docker daemon 不可达，调度空转（Docker Desktop 可能已退出）")
            return False
        self._clear_log_state("docker-unavailable")
        LOG.info("docker daemon reachable, container backend ready")
        return True

    def _refresh_config(self) -> None:
        """Pull the dispatch config from the server each tick and hot-apply changes.

        A failed fetch or an invalid payload keeps the last known good config;
        identical payloads are skipped so an idle server costs one cheap GET.
        """
        if self.server_url is None:
            return
        result = self.client.get_dispatch_config()
        if not result.ok or not isinstance(result.data, dict):
            self._log_changed(
                "config/refresh",
                logging.WARNING,
                "dispatch config refresh failed status=%s keeping last known config",
                result.status_code,
            )
            return
        if self._dispatch_payload == result.data:
            return
        try:
            config = DispatchConfig.from_payload({**result.data, "server": self.server_url})
        except Exception as exc:
            self._log_changed(
                "config/refresh",
                logging.WARNING,
                "dispatch config rejected keeping last known config error=%s",
                exc,
            )
            return
        previous = self.config
        self.config = config
        self._dispatch_payload = result.data
        self._clear_log_state("config/refresh")
        LOG.info(
            "dispatch config reloaded workers=%s interval=%ss",
            len(config.workers),
            config.runtime.interval,
        )
        self._apply_config_update(previous, config)

    def _apply_config_update(self, previous: DispatchConfig, config: DispatchConfig) -> None:
        # Execution mode and container settings are wired into container_manager,
        # which is not safe to swap mid-flight: warn and keep the old backend.
        if previous.runtime.execution != config.runtime.execution:
            LOG.warning(
                "runtime.execution changed %s -> %s: not hot-reloadable, restart the dispatcher to apply",
                previous.runtime.execution,
                config.runtime.execution,
            )
        elif config.runtime.execution == "container" and previous.container != config.container:
            LOG.warning("container config changed: not hot-reloadable, restart the dispatcher to apply")
        # Growing the thread pool is only safe while nothing runs; shrinking is
        # enforced by the dynamic max_workers check at dispatch time.
        desired = config.runtime.max_workers
        if desired > self._executor_max_workers and not self.futures:
            old_executor = self.executor
            old_cleanup = self.cleanup_executor
            self.executor = ThreadPoolExecutor(max_workers=desired)
            self.cleanup_executor = ThreadPoolExecutor(max_workers=max(1, min(8, desired)))
            self._executor_max_workers = desired
            old_executor.shutdown(wait=False)
            old_cleanup.shutdown(wait=False)
            LOG.info("executor resized max_workers=%s", desired)
        if not previous.workers and config.workers:
            # First worker(s) appeared: run their startup healthchecks on the next tick.
            self._startup_healthchecks_checked = False
            self._startup_retry_after = 0.0

    def _report_event(self, kind: str, project_id: str | None, payload: dict) -> bool:
        if self.server_url is None:
            return False
        result = self.client.post_event(kind, payload, project_id=project_id)
        if not result.ok:
            LOG.debug("event report failed kind=%s status=%s", kind, result.status_code)
            return False
        return True

    def _report_infra_alert(self, detail: str) -> None:
        """infra.failing 事件：基础设施故障（daemon 掉线/全场 unhealthy）时报警。

        server 挂了的情况天然报不出去（这就是为什么 daemon 告警也走 server
        事件而非本地 toast——server 挂时 web UI 也会挂，得靠 daemon 告警
        发出去的那条 + 人看 web 打不开判断）。10 分钟最小间隔防灌爆。
        """
        if self.server_url is None:
            return
        now = time.time()
        last = getattr(self, "_last_infra_alert_at", 0.0)
        if now - last < INFRA_ALERT_MIN_INTERVAL_SECONDS:
            return
        last_attempt = getattr(self, "_last_infra_alert_attempt_at", 0.0)
        if now - last_attempt < INFRA_ALERT_RETRY_SECONDS:
            return
        self._last_infra_alert_attempt_at = now
        LOG.error("infra alert: %s", detail)
        try:
            if self._report_event("infra.failing", None, {"detail": detail}):
                self._last_infra_alert_at = now
        except Exception:  # noqa: BLE001 — 告警失败不影响调度
            LOG.debug("infra alert report failed")

    def _validate_server_settings(self) -> None:
        settings = self.client.get_settings()
        interval = self.config.runtime.interval
        for name, value in (("intent_timeout", settings.intent_timeout), ("reason_timeout", settings.reason_timeout)):
            if value <= interval:
                raise RuntimeError(
                    f"server {name}={value}s must be greater than dispatcher interval={interval}s"
                )
            if value < interval * 2:
                LOG.warning(
                    "server %s is tight %s=%ss interval=%ss; heartbeat slack is only %ss",
                    name,
                    name,
                    value,
                    interval,
                    value - interval,
                )
                continue
            LOG.info(
                "server setting validated %s=%ss interval=%ss",
                name,
                value,
                interval,
            )

    def _run_startup_healthchecks(self, *, show_commands: bool) -> None:
        if not self.config.workers:
            # Fresh install with an empty config center: idle instead of failing so
            # the UI can add the first worker while the dispatcher keeps running.
            self._log_changed(
                "startup/no-workers",
                logging.WARNING,
                "no workers configured yet; waiting for the first worker to be added (scheduler idles)",
            )
            return
        results = run_startup_healthchecks(self.config, show_commands=show_commands)
        if any(result.ok for result in results):
            return
        raise RuntimeError(format_failure_summary(results))
