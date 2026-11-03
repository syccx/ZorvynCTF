"use client";

import * as React from "react";
import Link from "next/link";
import useSWR from "swr";
import {
  Activity,
  CircleCheck,
  CirclePause,
  Coins,
  Crosshair,
  Radio,
  Snail,
  Trophy,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import {
  fetchChallenges,
  fetchCompetitions,
  fetchEvents,
  fetchStagnantProjects,
  fetchUsageStats,
  type CairnEvent,
  type ChallengeCategory,
} from "@/lib/cairn";
import { CATEGORY_META, ALL_CATEGORIES } from "@/lib/categories";
import {
  clockOf,
  deriveRunningTasks,
  elapsedSince,
  eventDot,
  eventLabelKey,
  eventSummary,
} from "@/lib/events";
import { useLang } from "@/lib/i18n";
import {
  DispatcherBanner,
  DispatcherChip,
  useDispatcherStatus,
} from "@/components/dispatcher-status";
import { useEventStream, useFlagAlerts } from "@/lib/use-event-stream";

const EVENT_POLL_MS = 5000;
const EVENT_LIMIT = 120;
const EVENT_WINDOW = 500;

function ProgressRing({ solved, total }: { solved: number; total: number }) {
  const { t } = useLang();
  const ratio = total > 0 ? solved / total : 0;
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  return (
    <div className="relative flex size-32 items-center justify-center">
      <svg viewBox="0 0 128 128" className="size-32 -rotate-90">
        <circle
          cx="64"
          cy="64"
          r={radius}
          fill="none"
          strokeWidth="10"
          className="stroke-border/60"
        />
        <circle
          cx="64"
          cy="64"
          r={radius}
          fill="none"
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={circumference * (1 - ratio)}
          className="stroke-primary transition-all duration-700"
        />
      </svg>
      <div className="absolute flex flex-col items-center">
        <span className="font-mono text-2xl font-bold">
          {total > 0 ? `${Math.round(ratio * 100)}%` : "—"}
        </span>
        <span className="font-mono text-[11px] text-muted-foreground">
          {solved}/{total} {t("dash.solvedCount")}
        </span>
      </div>
    </div>
  );
}

function StatCard({
  icon: Icon,
  label,
  value,
  tone,
}: {
  icon: typeof Trophy;
  label: string;
  value: number | string;
  tone: string;
}) {
  return (
    <Card className="glass-card flex items-center gap-3 rounded-xl p-4 transition-all duration-300 hover:-translate-y-0.5 hover:border-primary/35">
      <div className={cn("flex size-9 items-center justify-center rounded-lg border", tone)}>
        <Icon className="size-4" />
      </div>
      <div>
        <div className="font-mono text-xl font-bold leading-none tabular-nums">{value}</div>
        <div className="mt-1 text-xs text-muted-foreground">{label}</div>
      </div>
    </Card>
  );
}

function formatTokens(count: number): string {
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M`;
  if (count >= 1_000) return `${(count / 1_000).toFixed(1)}k`;
  return String(count);
}

export default function DashboardPage() {
  const { t } = useLang();
  const { data: competitions } = useSWR("competitions", fetchCompetitions, {
    refreshInterval: 30000,
  });
  const { data: challenges, isLoading: challengesLoading } = useSWR(
    "challenges-all",
    () => fetchChallenges(),
    { refreshInterval: 10000 },
  );

  // Incremental event feed: first poll takes the recent tail, then only the
  // rows after the last seen id. Accumulation keeps dispatched events alive so
  // running-task pairing survives windows larger than one fetch. task.output
  // is the high-volume agent stream — it lives in the detail page's 实时过程
  // drawer, not in the status feed. SSE 推送负责即时性，5s 轮询兜底断线。
  const eventsRef = React.useRef<CairnEvent[]>([]);
  const { data: events, mutate: mutateEvents } = useSWR(
    "events-cursor",
    async () => {
      const since = eventsRef.current.at(-1)?.id;
      const fresh =
        since !== undefined
          ? await fetchEvents({ since_id: since, limit: EVENT_WINDOW, exclude_kind: "task.output" })
          : await fetchEvents({ latest: true, limit: EVENT_LIMIT, exclude_kind: "task.output" });
      if (fresh.length > 0) {
        const seen = new Set(eventsRef.current.map((event) => event.id));
        eventsRef.current = [
          ...eventsRef.current,
          ...fresh.filter((event) => !seen.has(event.id)),
        ].slice(-EVENT_WINDOW);
      }
      return eventsRef.current;
    },
    { refreshInterval: EVENT_POLL_MS },
  );

  const { onEvent: onFlagEvent } = useFlagAlerts(challenges);
  const { connected: streamLive } = useEventStream({
    exclude_kind: "task.output",
    onEvent: (event) => {
      mutateEvents();
      onFlagEvent(event);
    },
  });

  const dispatcher = useDispatcherStatus();
  const [competitionFilter, setCompetitionFilter] = React.useState<string>("all");


  const [, tickNow] = React.useReducer((state: number) => state + 1, 0);
  React.useEffect(() => {
    const timer = setInterval(tickNow, 15000);
    return () => clearInterval(timer);
  }, []);

  const effectiveFilter =
    competitionFilter !== "all" &&
    competitions?.some((c) => c.id === competitionFilter)
      ? competitionFilter
      : "all";

  // LLM token 用量（跟随比赛范围筛选）；dispatcher 每轮任务结束时采样上报。
  const { data: usage } = useSWR(
    ["usage", effectiveFilter],
    () =>
      fetchUsageStats(
        effectiveFilter === "all" ? undefined : { competitionId: effectiveFilter },
      ),
    { refreshInterval: 20000 },
  );
  const scoped =
    effectiveFilter === "all"
      ? (challenges ?? [])
      : (challenges ?? []).filter((c) => c.competition_id === effectiveFilter);

  const total = scoped.length;
  const solved = scoped.filter((c) => c.status === "solved").length;
  const running = scoped.filter((c) => c.status === "running").length;
  const paused = scoped.filter((c) => c.status === "paused").length;

  const categoryStats = React.useMemo(() => {
    const stats = new Map<ChallengeCategory, { total: number; solved: number }>();
    for (const category of ALL_CATEGORIES) stats.set(category, { total: 0, solved: 0 });
    for (const challenge of scoped) {
      const entry = stats.get(challenge.category);
      if (!entry) continue;
      entry.total += 1;
      if (challenge.status === "solved") entry.solved += 1;
    }
    return [...stats.entries()].filter(([, value]) => value.total > 0);
  }, [scoped]);

  const allRunningTasks = React.useMemo(
    () => deriveRunningTasks(events ?? []),
    [events],
  );
  // 停滞是粘性状态，服务端直接给当前集合（与 M7 看门狗同一套判定）——
  // 从事件流推导会被 500 条滚动窗口挤出丢失（服务端 6h 冷却内不重发事件）。
  const { data: stagnant } = useSWR(
    "stagnant-projects",
    fetchStagnantProjects,
    { refreshInterval: 30000 },
  );
  const stagnantProjectIds = React.useMemo(
    () => new Set(stagnant?.project_ids ?? []),
    [stagnant],
  );
  const stagnantCount = React.useMemo(() => {
    const scopedIds = new Set(scoped.map((c) => c.project_id).filter(Boolean));
    return [...stagnantProjectIds].filter((id) => scopedIds.has(id)).length;
  }, [stagnantProjectIds, scoped]);
  const runningTasks = React.useMemo(() => {
    if (effectiveFilter === "all") return allRunningTasks;
    const projectIds = new Set(scoped.map((c) => c.project_id).filter(Boolean));
    return allRunningTasks.filter((task) => projectIds.has(task.project_id ?? ""));
  }, [allRunningTasks, effectiveFilter, scoped]);
  const projectTitles = React.useMemo(() => {
    const titles = new Map<string, string>();
    for (const challenge of scoped) {
      if (challenge.project_id) titles.set(challenge.project_id, challenge.title);
    }
    return titles;
  }, [scoped]);
  const feed = React.useMemo(
    () => [...(events ?? [])].reverse(),
    [events],
  );

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-mono text-lg font-bold">{t("dash.title")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("dash.subtitle", { n: EVENT_POLL_MS / 1000 })}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <DispatcherChip status={dispatcher} />
          <Badge
            variant="outline"
            className={cn(
              "gap-1.5 font-mono text-[11px]",
              streamLive
                ? "border-success/40 bg-success/10 text-success"
                : "border-border/60 bg-muted/30 text-muted-foreground",
            )}
          >
            <Radio className={cn("size-3", streamLive && "animate-pulse")} />
            {streamLive ? t("dash.live") : t("dash.polling")}
          </Badge>
        </div>
      </div>

      {competitions && competitions.length > 1 && (
        <div className="mt-4 flex items-center gap-2">
          <span className="font-mono text-xs text-muted-foreground">{t("dash.scope")}</span>
          <Select value={effectiveFilter} onValueChange={setCompetitionFilter}>
            <SelectTrigger className="h-8 w-64 font-mono text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("dash.scope.all")}</SelectItem>
              {competitions.map((competition) => (
                <SelectItem key={competition.id} value={competition.id}>
                  <span className="font-mono">{competition.name}</span>
                  <span className="ml-2 text-xs text-muted-foreground">
                    {competition.solved_count}/{competition.challenge_count} {t("dash.solvedOf")}
                  </span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}

      <DispatcherBanner status={dispatcher} className="mt-4" />

      <div className="mt-6 grid grid-cols-2 gap-4 lg:grid-cols-6">
        <StatCard icon={Crosshair} label={t("stat.total")} value={total} tone="border-primary/40 bg-primary/10 text-primary" />
        <StatCard icon={Trophy} label={t("stat.solved")} value={solved} tone="border-success/40 bg-success/10 text-success" />
        <StatCard icon={Activity} label={t("stat.running")} value={running} tone="border-primary/40 bg-primary/10 text-primary" />
        <StatCard icon={CirclePause} label={t("stat.paused")} value={paused} tone="border-warning/40 bg-warning/10 text-warning" />
        <StatCard
          icon={Snail}
          label={t("stat.stagnant")}
          value={stagnantCount}
          tone={
            stagnantCount > 0
              ? "border-destructive/40 bg-destructive/10 text-destructive"
              : "border-border/40 bg-muted/20 text-muted-foreground"
          }
        />
        <StatCard
          icon={Coins}
          label={usage && usage.calls > 0 ? t("stat.tokens.calls", { n: usage.calls }) : t("stat.tokens")}
          value={
            usage && usage.calls > 0
              ? formatTokens(usage.input_tokens + usage.output_tokens)
              : "—"
          }
          tone="border-primary/40 bg-primary/10 text-primary"
        />
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="glass-card rounded-xl p-5 lg:col-span-2">
          <div className="flex items-center justify-between">
            <h2 className="section-title font-mono text-sm font-semibold">{t("dash.card.progress")}</h2>
            <Link
              href="/challenges"
              className="font-mono text-xs text-primary/80 transition-colors hover:text-primary"
            >
              {t("dash.card.progress.link")}
            </Link>
          </div>
          {challengesLoading ? (
            <div className="mt-4 flex items-center gap-6">
              <Skeleton className="size-32 rounded-full" />
              <div className="flex-1 space-y-3">
                {[0, 1, 2].map((i) => (
                  <Skeleton key={i} className="h-6 w-full" />
                ))}
              </div>
            </div>
          ) : total === 0 ? (
            <div className="flex h-40 flex-col items-center justify-center gap-2 text-center">
              <Trophy className="size-8 text-muted-foreground/40" />
              <p className="font-mono text-sm text-muted-foreground">{t("dash.empty.progress")}</p>
              <Link
                href="/challenges"
                className="font-mono text-xs text-primary/80 transition-colors hover:text-primary"
              >
                {t("dash.empty.progress.link")}
              </Link>
            </div>
          ) : (
            <div className="mt-4 flex flex-col gap-6 sm:flex-row sm:items-center">
              <ProgressRing solved={solved} total={total} />
              <div className="flex-1 space-y-3">
                {categoryStats.map(([category, stat]) => {
                  const meta = CATEGORY_META[category];
                  const ratio = stat.total ? stat.solved / stat.total : 0;
                  return (
                    <div key={category} className="flex items-center gap-3">
                      <span className="w-14 shrink-0 font-mono text-[12px] text-muted-foreground">
                        {meta.label}
                      </span>
                      <div className="h-2 flex-1 overflow-hidden rounded-full bg-border/40">
                        <div
                          className={cn("h-full rounded-full transition-all duration-700", meta.bar)}
                          style={{ width: `${ratio * 100}%` }}
                        />
                      </div>
                      <span className="w-12 shrink-0 text-right font-mono text-[12px] text-muted-foreground">
                        {stat.solved}/{stat.total}
                      </span>
                    </div>
                  );
                })}
                {competitions && competitions.length > 0 && (
                  <div className="flex flex-wrap gap-2 border-t border-border/60 pt-3">
                    {competitions.map((competition) => (
                      <Badge
                        key={competition.id}
                        variant="outline"
                        className="font-mono text-[11px] text-muted-foreground"
                      >
                        {competition.name} {competition.solved_count}/
                        {competition.challenge_count}
                      </Badge>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </Card>

        <Card className="glass-card flex max-h-[420px] flex-col rounded-xl p-5">
          <h2 className="section-title font-mono text-sm font-semibold">{t("dash.card.feed")}</h2>
          {feed.length === 0 ? (
            <p className="mt-6 text-center text-xs text-muted-foreground/70">
              {t("dash.empty.feed")}
            </p>
          ) : (
            <ScrollArea className="mt-3 min-h-0 flex-1 pr-2">
              <div className="space-y-2.5">
                {feed.map((event) => (
                  <div key={event.id} className="flex items-start gap-2.5">
                    <span
                      className={cn(
                        "mt-1.5 size-1.5 shrink-0 rounded-full",
                        eventDot(event.kind),
                      )}
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="truncate text-[12px] font-medium">
                          {(() => {
                            const key = eventLabelKey(event.kind);
                            return key ? t(key) : event.kind;
                          })()}
                        </span>
                        <span className="shrink-0 font-mono text-[11px] text-muted-foreground/60">
                          {clockOf(event.created_at)}
                        </span>
                      </div>
                      {eventSummary(event, t) && (
                        <p className="truncate text-[12px] text-muted-foreground">
                          {eventSummary(event, t)}
                        </p>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </ScrollArea>
          )}
        </Card>
      </div>

      <Card className="glass-card mt-4 rounded-xl p-5">
        <div className="flex items-center justify-between">
          <h2 className="section-title font-mono text-sm font-semibold">{t("dash.card.tasks")}</h2>
          <span className="font-mono text-[12px] text-muted-foreground">
            {t("dash.tasksCount", { n: runningTasks.length })}
          </span>
        </div>
        {runningTasks.length === 0 ? (
          <div className="flex h-24 flex-col items-center justify-center gap-1.5">
            <CircleCheck className="size-6 text-muted-foreground/40" />
            <p className="text-xs text-muted-foreground/70">
              {t("dash.empty.tasks")}
            </p>
          </div>
        ) : (
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {runningTasks.map((task) => (
              <div
                key={task.key}
                className="flex items-center justify-between gap-2 rounded-lg border border-primary/25 bg-primary/5 px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="truncate font-mono text-xs font-medium">
                    {projectTitles.get(task.project_id ?? "") ?? task.project_id}
                  </div>
                  <div className="font-mono text-[11px] text-muted-foreground">
                    {task.task_type} · {task.worker}
                  </div>
                </div>
                <span className="flex shrink-0 items-center gap-1 font-mono text-[11px] text-primary">
                  <span className="size-1.5 animate-pulse rounded-full bg-primary" />
                  {elapsedSince(task.since)}
                </span>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
