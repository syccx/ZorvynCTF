"use client";

import * as React from "react";
import { toast } from "sonner";
import {
  fetchAllFlagCandidates,
  fetchEvents,
  fetchFlagCandidates,
  type ZorvynEvent,
  type ChallengeSummary,
} from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

/**
 * SSE 订阅：把 /events/stream 的增量事件推给回调。
 *
 * 自管重连（而非依赖 EventSource 自动重连）——自动重连会用连接建立时的旧
 * since_id 把事件重放一遍；每次重连带上最新游标则零丢失、零重复。
 * 首连前先取当前事件尾部作游标，只消费「打开页面之后」发生的事件。
 */
export function useEventStream(options: {
  enabled?: boolean;
  project_id?: string | null;
  challenge_id?: string | null;
  exclude_kind?: string;
  include_kind?: string;
  onEvent?: (event: ZorvynEvent) => void;
}): { connected: boolean } {
  const { enabled = true, project_id, challenge_id, exclude_kind, include_kind } = options;
  const [connected, setConnected] = React.useState(false);
  const onEventRef = React.useRef(options.onEvent);
  onEventRef.current = options.onEvent;

  const scopeKey = `${enabled ? "1" : "0"}|${project_id ?? ""}|${challenge_id ?? ""}|${exclude_kind ?? ""}|${include_kind ?? ""}`;

  React.useEffect(() => {
    const [enabledFlag, scopeProject, scopeChallenge, scopeExclude, scopeInclude] = scopeKey.split("|");
    if (enabledFlag !== "1") {
      setConnected(false);
      return;
    }
    let source: EventSource | null = null;
    let disposed = false;
    let lastId = 0;
    let failures = 0;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const connect = () => {
      if (disposed) return;
      const search = new URLSearchParams();
      if (lastId > 0) search.set("since_id", String(lastId));
      if (scopeProject) search.set("project_id", scopeProject);
      if (scopeChallenge) search.set("challenge_id", scopeChallenge);
      if (scopeExclude) search.set("exclude_kind", scopeExclude);
      if (scopeInclude) search.set("include_kind", scopeInclude);
      const query = search.toString();
      source = new EventSource(`/api/zorvyn/events/stream${query ? `?${query}` : ""}`);
      source.onopen = () => {
        failures = 0;
        setConnected(true);
      };
      source.onmessage = (message) => {
        try {
          const event = JSON.parse(message.data as string) as ZorvynEvent;
          if (event.id <= lastId) return; // 残余重放按 id 丢弃
          lastId = event.id;
          onEventRef.current?.(event);
        } catch {
          // 畸形行忽略——SSE 只承载 JSON data。
        }
      };
      source.onerror = () => {
        setConnected(false);
        source?.close();
        source = null;
        if (disposed) return;
        failures += 1;
        reconnectTimer = setTimeout(connect, Math.min(1000 * failures, 5000));
      };
    };

    (async () => {
      // 游标起点 = 当前最新事件；查询失败不阻塞订阅（服务端从 0 重放也能靠上面的去重兜底）。
      try {
        const scope: Parameters<typeof fetchEvents>[0] = { latest: true, limit: 1 };
        if (scopeProject) scope.project_id = scopeProject;
        if (scopeChallenge) scope.challenge_id = scopeChallenge;
        if (scopeInclude) scope.include_kind = scopeInclude;
        const tail = await fetchEvents(scope);
        lastId = tail[0]?.id ?? 0;
      } catch {
        lastId = 0;
      }
      connect();
    })();

    return () => {
      disposed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      source?.close();
    };
  }, [scopeKey]);

  return { connected };
}

/**
 * flag 候选哨兵：task.finished 时扫一眼该题的候选，发现新 flag 就
 * toast（带一键复制）+ 桌面通知（仅当浏览器通知权限已授予时发）。
 * 基线在页面加载时就建立——只登记已有候选不提醒；若拖到第一个
 * task.finished 才建基线，「打开页面后解出的第一题」会被当成基线吞掉。
 */
export function useFlagAlerts(challenges: ChallengeSummary[] | undefined) {
  const { t } = useLang();
  const byProject = React.useMemo(() => {
    const map = new Map<string, ChallengeSummary>();
    for (const challenge of challenges ?? []) {
      if (challenge.project_id) map.set(challenge.project_id, challenge);
    }
    return map;
  }, [challenges]);
  const knownRef = React.useRef<Map<string, Set<string>> | null>(null);
  const inflightRef = React.useRef(new Set<string>());
  // 基线首扫完成前到达的解题事件——建好基线后要复查一遍，不然首个 flag 会被静默吞掉。
  const pendingRef = React.useRef(new Set<string>());

  const check = React.useCallback(
    (challenge: ChallengeSummary) => {
      if (inflightRef.current.has(challenge.id)) return;
      inflightRef.current.add(challenge.id);
      fetchFlagCandidates(challenge.id)
        .then((candidates) => {
          if (knownRef.current === null) {
            // 基线还没建好：先记账，建好后复查提醒。
            pendingRef.current.add(challenge.id);
            return;
          }
          const seen = knownRef.current.get(challenge.id) ?? new Set<string>();
          const fresh = candidates.filter((entry) => !seen.has(entry.flag));
          seen.clear();
          for (const entry of candidates) seen.add(entry.flag);
          knownRef.current.set(challenge.id, seen);
          for (const entry of fresh) {
            toast.success(t("ch.notify.flagTitle", { title: challenge.title }), {
              description: entry.flag,
              duration: 12000,
              action: {
                label: t("ch.notify.copy"),
                onClick: () => {
                  navigator.clipboard
                    .writeText(entry.flag)
                    .then(() =>
                      toast.success(t("ch.notify.copied"), { description: entry.flag }),
                    )
                    .catch(() => toast.error(t("ch.notify.copyFailed")));
                },
              },
            });
          }
          if (fresh.length > 0 && typeof Notification !== "undefined" && Notification.permission === "granted") {
            try {
              const notification = new Notification(t("ch.notify.flagTitle", { title: challenge.title }), {
                body: fresh.map((entry) => entry.flag).join("\n"),
                tag: `zorvyn-flag-${challenge.id}`,
              });
              notification.onclick = () => {
                window.focus();
                window.location.assign(`/challenges/${challenge.id}`);
              };
            } catch {
              // 通知构造失败（权限中途收回等）无所谓，toast 已经提示过。
            }
          }
        })
        .catch(() => {
          // 候选查询失败静默：哨兵是锦上添花，不能吵。
        })
        .finally(() => {
          inflightRef.current.delete(challenge.id);
        });
    },
    [t],
  );

  React.useEffect(() => {
    if (knownRef.current !== null) return;
    const targets = (challenges ?? []).filter((challenge) => challenge.project_id);
    if (challenges === undefined || targets.length === 0) return;
    let cancelled = false;
    // 单次批量接口替代 N+1 并发扫描，避免 30-50 题赛事瞬间打满浏览器同源连接池。
    fetchAllFlagCandidates()
      .then((byChallenge) => {
        if (cancelled || knownRef.current !== null) return;
        knownRef.current = new Map(
          targets.map((challenge) => [
            challenge.id,
            new Set((byChallenge[challenge.id] ?? []).map((entry) => entry.flag)),
          ]),
        );
        const pending = [...pendingRef.current];
        pendingRef.current.clear();
        for (const id of pending) {
          const challenge = targets.find((c) => c.id === id);
          if (challenge) check(challenge);
        }
      })
      .catch(() => {
        if (cancelled || knownRef.current !== null) return;
        knownRef.current = new Map();
      });
    return () => {
      cancelled = true;
    };
  }, [challenges, check]);

  const onEvent = React.useCallback(
    (event: ZorvynEvent) => {
      if (event.kind !== "task.finished" || !event.project_id) return;
      const challenge = byProject.get(event.project_id);
      if (!challenge) return;
      check(challenge);
    },
    [byProject, check],
  );

  return { onEvent };
}
