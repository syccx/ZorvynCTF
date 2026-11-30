"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Container,
  Copy,
  Download,
  Globe,
  Loader2,
  MessageSquarePlus,
  Pause,
  Pencil,
  Pin,
  PinOff,
  Play,
  RotateCcw,
  Terminal,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { LiveProcessSheet } from "@/components/live-process";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { useDispatcherStatus } from "@/components/dispatcher-status";
import { WriteupPanel } from "@/components/challenges/writeup-panel";
import { QaPanel } from "@/components/challenges/qa-panel";
import { AttachmentsCard } from "@/components/challenges/attachments-card";
import { WorkspaceCard } from "@/components/challenges/workspace-card";
import { FlagSubmitCard } from "@/components/challenges/flag-submit-card";
import { NodeDetailDrawer } from "@/components/challenges/node-detail-drawer";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import {
  createHint,
  deleteChallenge,
  fetchChallenge,
  fetchChallengeContainerStatus,
  fetchChallengeFlags,
  fetchEvents,
  fetchFlagCandidates,
  fetchPlatformConfig,
  fetchProject,
  fetchProjectExport,
  fetchUsageStats,
  fetchWorkersRuntime,
  requestContainerCleanup,
  restartChallenge,
  updateChallenge,
  updateChallengeStatus,
  type ChallengeCategory,
} from "@/lib/zorvyn";
import { ALL_CATEGORIES, CATEGORY_META, STATUS_META } from "@/lib/categories";
import { clockOf, eventDot, eventLabelKey, eventSummary } from "@/lib/events";
import { useLang } from "@/lib/i18n";
import { useEventStream } from "@/lib/use-event-stream";
import type { SelectedEntity } from "@/components/challenges/attack-graph";

// react-flow + dagre 只有攻击图 tab 需要，懒加载削减详情页首屏体积。
const AttackGraph = dynamic(
  () =>
    import("@/components/challenges/attack-graph").then((m) => m.AttackGraph),
  {
    ssr: false,
    loading: () => <Skeleton className="h-72 rounded-xl" />,
  },
);

const TAB_VALUES = ["graph", "timeline", "activity", "hints", "qa", "writeup", "files", "detail"] as const;

export default function ChallengeDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const challengeId = params?.id ?? "";
  const { t } = useLang();
  const tabParam = searchParams.get("tab");
  const activeTab = (TAB_VALUES as readonly string[]).includes(tabParam ?? "")
    ? (tabParam as (typeof TAB_VALUES)[number])
    : "graph";

  const [streamLive, setStreamLive] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const pollMs = streamLive ? 30_000 : 5000;

  const { data: challenge, error, isLoading, mutate: mutateChallenge } = useSWR(
    challengeId ? ["challenge", challengeId] : null,
    () => fetchChallenge(challengeId),
    { refreshInterval: pollMs },
  );
  const { data: containerStatus, mutate: mutateContainerStatus } = useSWR(
    challengeId ? ["challenge-container-status", challengeId] : null,
    () => fetchChallengeContainerStatus(challengeId),
    { refreshInterval: 10000, revalidateOnFocus: false },
  );
  const projectId = challenge?.project_id ?? null;

  const {
    data: project,
    isLoading: projectLoading,
    mutate: mutateProject,
  } = useSWR(
    projectId ? ["project", projectId] : null,
    () => fetchProject(projectId!),
    { refreshInterval: pollMs },
  );
  const { data: flags, mutate: mutateFlags } = useSWR(
    challengeId ? ["flags", challengeId] : null,
    () => fetchChallengeFlags(challengeId),
  );
  // Agent 打出 flag 时自动浮出候选条；已记录的 flag 由后端排除。
  const { data: candidates, mutate: mutateCandidates } = useSWR(
    challengeId ? ["flag-candidates", challengeId] : null,
    () => fetchFlagCandidates(challengeId),
    { refreshInterval: streamLive ? 30_000 : 8000 },
  );
  const { data: events, mutate: mutateEvents } = useSWR(
    projectId ? ["events-project", projectId] : null,
    // 高频 task.output 由「实时过程」抽屉单独消费，动态 tab 只看状态流。
    () => fetchEvents({ project_id: projectId!, limit: 100, latest: true, exclude_kind: "task.output" }),
    { refreshInterval: pollMs },
  );
  const { data: timeline } = useSWR(
    projectId ? ["timeline", projectId] : null,
    () => fetchProjectExport(projectId!, "timeline"),
  );
  // 本题 agent 的 token 消耗（dispatcher 从 claude result 消息采样上报）。
  const { data: usage, mutate: mutateUsage } = useSWR(
    projectId ? ["usage-project", projectId] : null,
    () => fetchUsageStats({ projectId: projectId! }),
    { refreshInterval: streamLive ? 45_000 : 15000 },
  );

  // SSE 实时推送：projectId 就绪后才建立定向 SSE，在线时 SWR 降频至 30s 兜底。
  const refreshRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  React.useEffect(() => {
    return () => {
      if (refreshRef.current) {
        clearTimeout(refreshRef.current);
        refreshRef.current = null;
      }
    };
  }, []);
  const { data: platformBound } = useSWR(
    challenge ? ["platform-config", challenge.competition_id] : null,
    () => fetchPlatformConfig(challenge!.competition_id),
    { revalidateOnFocus: false },
  );
  const workingIntentCount = project
    ? project.intents.filter(
        (item) => item.to === null && item.concluded_at === null && item.worker !== null,
      ).length
    : (challenge?.project?.working_intent_count ?? 0);
  const isReasonRunning = Boolean(
    project?.project.reason ?? challenge?.project?.reason,
  );
  const isIdleRunning =
    challenge?.status === "running" && workingIntentCount === 0 && !isReasonRunning;
  const dispatcher = useDispatcherStatus();
  const { data: workersRuntime } = useSWR(
    isIdleRunning ? "workers-runtime" : null,
    fetchWorkersRuntime,
    { refreshInterval: 8000 },
  );
  const diagMessage = React.useMemo(() => {
    if (!isIdleRunning || !challenge) return null;
    if (dispatcher && !dispatcher.online) return t("cd.diag.offline");
    if (!workersRuntime) return null;
    const matching = workersRuntime.filter(
      (worker) =>
        worker.enabled &&
        (worker.categories.length === 0 || worker.categories.includes(challenge.category)),
    );
    if (matching.length === 0) return t("cd.diag.noWorker");
    if (matching.every((worker) => worker.health !== "healthy" && worker.cooldown_seconds > 0)) {
      return t("cd.diag.cooldown");
    }
    const available = matching.filter(
      (worker) =>
        worker.health === "healthy" && worker.running_slots < worker.max_running,
    );
    if (available.length === 0) return t("cd.diag.busy");
    return null;
  }, [isIdleRunning, challenge, dispatcher, workersRuntime, t]);
  const { connected: detailStreamConnected } = useEventStream({
    enabled: Boolean(projectId),
    project_id: projectId,
    exclude_kind: "task.output",
    onEvent: () => {
      if (refreshRef.current) return;
      refreshRef.current = setTimeout(() => {
        refreshRef.current = null;
        void mutateChallenge();
        void mutateProject();
        void mutateEvents();
        void mutateCandidates();
        void mutateFlags();
        void mutateUsage();
      }, 1200);
    },
  });
  React.useEffect(() => {
    setStreamLive(detailStreamConnected);
  }, [detailStreamConnected]);

  const [selected, setSelected] = React.useState<SelectedEntity | null>(null);
  const [acting, setActing] = React.useState<string | null>(null);
  const [liveOpen, setLiveOpen] = React.useState(false);
  const [hintText, setHintText] = React.useState("");
  const [savingHint, setSavingHint] = React.useState(false);
  const [envEditing, setEnvEditing] = React.useState(false);
  const [envDraft, setEnvDraft] = React.useState("");
  const [savingEnv, setSavingEnv] = React.useState(false);
  const [draft, setDraft] = React.useState<{
    title: string;
    category: ChallengeCategory;
    difficulty: number;
    points: number;
    description: string;
    env_url: string;
    goal_text: string;
  } | null>(null);

  React.useEffect(() => {
    if (challenge && draft === null) {
      setDraft({
        title: challenge.title,
        category: challenge.category,
        difficulty: challenge.difficulty,
        points: challenge.points,
        description: challenge.description,
        env_url: challenge.env_url,
        goal_text: challenge.goal_text,
      });
    }
  }, [challenge, draft]);

  const refreshAll = React.useCallback(() => {
    void mutateProject();
    void mutateFlags();
    void mutateEvents();
  }, [mutateProject, mutateFlags, mutateEvents]);

  const handleFlagChanged = React.useCallback(() => {
    void mutateChallenge();
    void mutateCandidates();
    refreshAll();
  }, [mutateChallenge, mutateCandidates, refreshAll]);

  const handleCloseDrawer = React.useCallback(() => setSelected(null), []);

  async function run(action: string, fn: () => Promise<unknown>, done: string) {
    setActing(action);
    try {
      await fn();
      toast.success(done);
      refreshAll();
      mutateChallenge();
    } catch (err) {
      toast.error(t("ch.toast.actionFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setActing(null);
    }
  }

  async function injectHint() {
    if (!projectId || !hintText.trim()) return;
    setSavingHint(true);
    try {
      await createHint(projectId, hintText.trim());
      toast.success(t("cd.flag.injectedToast"));
      setHintText("");
      mutateProject();
    } catch (err) {
      toast.error(t("cd.hints.injectFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSavingHint(false);
    }
  }

  async function injectHintAndPivot() {
    if (!projectId || !hintText.trim() || !challenge) return;
    setSavingHint(true);
    try {
      await createHint(projectId, hintText.trim());
      await updateChallengeStatus(challenge.id, "stopped");
      await updateChallengeStatus(challenge.id, "active");
      toast.success(t("cd.hint.pivoted"));
      setHintText("");
      refreshAll();
      mutateChallenge();
    } catch (err) {
      toast.error(t("cd.hints.injectFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSavingHint(false);
    }
  }

  async function saveQuickEnv(pivot: boolean) {
    if (!challenge) return;
    setSavingEnv(true);
    try {
      const nextUrl = envDraft.trim();
      await updateChallenge(challenge.id, { env_url: nextUrl });
      if (pivot && challenge.status === "running") {
        await updateChallengeStatus(challenge.id, "stopped");
        await updateChallengeStatus(challenge.id, "active");
        toast.success(t("cd.env.updatedPivot"));
      } else {
        toast.success(t("cd.env.updated"));
      }
      setDraft((prev) => (prev ? { ...prev, env_url: nextUrl } : prev));
      setEnvEditing(false);
      refreshAll();
      mutateChallenge();
    } catch (err) {
      toast.error(t("cd.detail.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSavingEnv(false);
    }
  }

  async function saveDetail() {
    if (!challenge || !draft) return;
    setActing("save");
    try {
      await updateChallenge(challenge.id, {
        title: draft.title.trim() || challenge.title,
        category: draft.category,
        difficulty: Math.min(10, Math.max(0, Math.round(draft.difficulty) || 0)),
        points: Math.max(0, Math.round(draft.points) || 0),
        description: draft.description,
        env_url: draft.env_url,
        goal_text: draft.goal_text,
      });
      toast.success(t("cd.detail.saved"), {
        description: t("cd.detail.savedHint"),
      });
      mutateChallenge();
      mutateProject();
    } catch (err) {
      toast.error(t("cd.detail.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setActing(null);
    }
  }

  function downloadExport(format: "yaml" | "timeline") {
    if (!projectId) return;
    void (async () => {
      try {
        const text = await fetchProjectExport(projectId, format);
        const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `${challenge?.title ?? projectId}.${format === "yaml" ? "yaml" : "timeline.txt"}`;
        anchor.click();
        URL.revokeObjectURL(url);
      } catch (err) {
        toast.error(t("cd.exportFailed"), {
          description: err instanceof Error ? err.message : String(err),
        });
      }
    })();
  }

  async function copyTimeline() {
    if (!timeline) return;
    try {
      await navigator.clipboard.writeText(timeline);
      toast.success(t("cd.timeline.copied"));
    } catch {
      toast.error(t("cd.timeline.copyFailed"));
    }
  }

  if (isLoading) {
    return (
      <div className="animate-page-enter mx-auto max-w-6xl space-y-4">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-72 rounded-xl" />
      </div>
    );
  }

  if (error || !challenge) {
    return (
      <div className="animate-page-enter mx-auto max-w-6xl">
        <div className="glass-card rounded-xl p-10 text-center">
          <p className="font-mono text-sm text-destructive">
            {error ? t("cd.loadFailed") : t("cd.notFound")}
          </p>
          <Button variant="outline" className="mt-5" asChild>
            <Link href="/challenges">
              <ArrowLeft className="size-4" />
              {t("cd.back")}
            </Link>
          </Button>
        </div>
      </div>
    );
  }

  const category = CATEGORY_META[challenge.category];
  const status = STATUS_META[challenge.status];
  const CategoryIcon = category.icon;
  const canRestart =
    challenge.status === "solved" || challenge.project?.status === "completed";
  const feed = [...(events ?? [])].reverse();

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <Link
        href="/challenges"
        className="inline-flex items-center gap-1 font-mono text-xs text-muted-foreground transition-colors hover:text-primary"
      >
        <ArrowLeft className="size-3.5" />
        {t("cd.back")}
      </Link>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="font-mono text-lg font-bold">{challenge.title}</h1>
          <Badge variant="outline" className={cn("gap-1 font-mono text-[11px]", category.badge)}>
            <CategoryIcon className="size-3" />
            {t(`cat.${challenge.category}`)}
          </Badge>
          <Badge
            variant="outline"
            className={cn("font-mono text-[11px]", status.badge, challenge.status === "running" && "animate-pulse-glow")}
          >
            {t(`status.${challenge.status}`)}
          </Badge>
          <span className="font-mono text-xs text-muted-foreground">
            {t("ch.difficulty", { n: challenge.difficulty })} · {t("ch.card.points", { n: challenge.points })}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <Button
            variant="outline"
            size="sm"
            className="border-primary/40 bg-primary/10 font-mono text-xs text-primary hover:bg-primary/20"
            disabled={!projectId}
            onClick={() => setLiveOpen(true)}
          >
            <Terminal className="size-3.5" />
            {t("cd.liveProcess")}
          </Button>
          {challenge.status !== "solved" && (
            <Button
              variant="outline"
              size="sm"
              className={cn(
                "font-mono text-xs",
                (challenge.priority ?? 0) > 0 && "border-primary/40 bg-primary/10 text-primary",
              )}
              disabled={acting !== null}
              onClick={() =>
                run(
                  "pin",
                  () =>
                    updateChallenge(challenge.id, {
                      priority: (challenge.priority ?? 0) > 0 ? 0 : 1,
                    }),
                  (challenge.priority ?? 0) > 0 ? t("ch.unpin") : t("ch.pin"),
                )
              }
            >
              {acting === "pin" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (challenge.priority ?? 0) > 0 ? (
                <PinOff className="size-3.5" />
              ) : (
                <Pin className="size-3.5" />
              )}
              {(challenge.priority ?? 0) > 0 ? t("ch.pinnedBadge") : t("ch.pin")}
            </Button>
          )}
          {challenge.status !== "solved" && (
            <Button
              variant="outline"
              size="sm"
              className="font-mono text-xs"
              disabled={acting !== null}
              onClick={() =>
                run(
                  "toggle",
                  () =>
                    updateChallengeStatus(
                      challenge.id,
                      challenge.status === "paused" ? "active" : "stopped",
                    ),
                  challenge.status === "paused" ? t("ch.toast.toggled") : t("ch.toast.paused"),
                )
              }
            >
              {acting === "toggle" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : challenge.status === "paused" ? (
                <Play className="size-3.5" />
              ) : (
                <Pause className="size-3.5" />
              )}
              {challenge.status === "paused" ? t("ch.card.resume") : t("ch.card.pause")}
            </Button>
          )}
          {canRestart && (
            <Button
              variant="outline"
              size="sm"
              className="font-mono text-xs"
              disabled={acting !== null}
              onClick={() =>
                run("restart", () => restartChallenge(challenge.id), t("ch.toast.restarted"))
              }
            >
              {acting === "restart" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <RotateCcw className="size-3.5" />
              )}
              {t("ch.card.restart")}
            </Button>
          )}
          {challenge.project && challenge.status !== "running" && (
            <Button
              variant="outline"
              size="sm"
              className={
                containerStatus?.exists
                  ? "border-amber-500/60 bg-amber-500/15 font-mono text-xs text-amber-400 shadow-[0_0_12px_rgba(245,158,11,0.4)] hover:border-destructive/60 hover:bg-destructive/15 hover:text-destructive"
                  : "font-mono text-xs text-muted-foreground/50 opacity-55"
              }
              disabled={acting !== null || containerStatus?.exists === false}
              title={
                containerStatus
                  ? containerStatus.exists
                    ? `容器存在（${containerStatus.state}：${containerStatus.container_name}），点击手动删除`
                    : "容器已删除 / 不存在"
                  : t("ch.card.container")
              }
              onClick={async () => {
                await run(
                  "container",
                  () => requestContainerCleanup(challenge.id),
                  t("ch.toast.containerCleaned"),
                );
                setTimeout(() => void mutateContainerStatus(), 1500);
              }}
            >
              {acting === "container" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Container className="size-3.5" />
              )}
              {containerStatus?.exists === false ? "容器已删" : t("cd.deleteContainer")}
            </Button>
          )}
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-destructive"
            aria-label={t("cd.delete")}
            disabled={acting !== null}
            onClick={() => setDeleteOpen(true)}
          >
            {acting === "delete" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Trash2 className="size-3.5" />
            )}
          </Button>
          <ConfirmDialog
            open={deleteOpen}
            onOpenChange={setDeleteOpen}
            title={t("cd.delete")}
            description={t("ch.toast.confirmDelete", { title: challenge.title })}
            confirmLabel={t("c.delete")}
            destructive
            onConfirm={async () => {
              setActing("delete");
              try {
                await deleteChallenge(challenge.id);
                toast.success(t("ch.toast.deleted"));
                router.push("/challenges");
              } catch (err) {
                toast.error(t("ch.toast.deleteFailed"), {
                  description: err instanceof Error ? err.message : String(err),
                });
              } finally {
                setActing(null);
              }
            }}
          />
        </div>
      </div>

      {/* 动态靶机地址快捷栏：支持一键复制与快速续期换端口 */}
      <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-border/60 bg-background/40 px-3 py-2 text-xs">
        <Globe className="size-3.5 shrink-0 text-primary/80" />
        {envEditing ? (
          <>
            <Input
              value={envDraft}
              onChange={(event) => setEnvDraft(event.target.value)}
              placeholder={t("cd.env.placeholder")}
              className="h-8 min-w-[220px] flex-1 font-mono text-xs"
              disabled={savingEnv}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !savingEnv) void saveQuickEnv(false);
                if (event.key === "Escape") setEnvEditing(false);
              }}
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-8 font-mono text-xs"
              disabled={savingEnv}
              onClick={() => void saveQuickEnv(false)}
            >
              {savingEnv ? <Loader2 className="size-3 animate-spin" /> : <Check className="size-3" />}
              {t("cd.env.save")}
            </Button>
            {challenge.status === "running" && (
              <Button
                type="button"
                size="sm"
                className="h-8 font-mono text-xs"
                disabled={savingEnv}
                onClick={() => void saveQuickEnv(true)}
              >
                {savingEnv ? <Loader2 className="size-3 animate-spin" /> : <Zap className="size-3" />}
                {t("cd.env.saveAndPivot")}
              </Button>
            )}
            <Button
              type="button"
              size="icon"
              variant="ghost"
              className="size-8"
              disabled={savingEnv}
              onClick={() => setEnvEditing(false)}
            >
              <X className="size-3.5" />
            </Button>
          </>
        ) : (
          <>
            <span className="min-w-0 flex-1 truncate font-mono text-muted-foreground">
              {challenge.env_url || t("cd.env.placeholder")}
            </span>
            {challenge.env_url && (
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 px-2 font-mono text-[11px]"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(challenge.env_url);
                    toast.success(t("ch.card.envCopied"));
                  } catch {
                    toast.error(t("ch.toast.actionFailed"));
                  }
                }}
              >
                <Copy className="size-3" />
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="h-7 gap-1 px-2 font-mono text-[11px] text-primary hover:text-primary"
              onClick={() => {
                setEnvDraft(challenge.env_url || "");
                setEnvEditing(true);
              }}
            >
              <Pencil className="size-3" />
              {t("cd.env.edit")}
            </Button>
          </>
        )}
      </div>

      {diagMessage && (
        <div className="mt-4 flex items-center justify-between gap-3 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-300">
          <div className="flex items-center gap-2">
            <AlertTriangle className="size-4 shrink-0" />
            <span>{diagMessage}</span>
          </div>
          <Link
            href="/workers"
            className="shrink-0 font-mono underline underline-offset-4 hover:text-amber-200"
          >
            {t("nav.workers")}
          </Link>
        </div>
      )}

      <FlagSubmitCard
        challengeId={challengeId}
        flags={flags}
        candidates={candidates}
        platformBound={platformBound}
        onChanged={handleFlagChanged}
      />

      <Tabs
        value={activeTab}
        onValueChange={(value) => router.replace(`?tab=${value}`, { scroll: false })}
        className="mt-4"
      >
        <TabsList>
          <TabsTrigger value="graph" className="font-mono text-xs">{t("cd.tab.graph")}</TabsTrigger>
          <TabsTrigger value="timeline" className="font-mono text-xs">{t("cd.tab.timeline")}</TabsTrigger>
          <TabsTrigger value="activity" className="font-mono text-xs">{t("cd.tab.activity")}</TabsTrigger>
          <TabsTrigger value="hints" className="font-mono text-xs">
            {t("cd.tab.hints")} {project ? `(${project.hints.length})` : ""}
          </TabsTrigger>
          <TabsTrigger value="qa" className="font-mono text-xs">{t("cd.tab.qa")}</TabsTrigger>
          <TabsTrigger value="writeup" className="font-mono text-xs">
            WP {challenge.status === "solved" && (
              <span className="ml-1 inline-block size-1.5 rounded-full bg-success align-middle" />
            )}
          </TabsTrigger>
          <TabsTrigger value="files" className="font-mono text-xs">文件与工作区</TabsTrigger>
          <TabsTrigger value="detail" className="font-mono text-xs">{t("cd.tab.detail")}</TabsTrigger>
        </TabsList>

        <TabsContent value="graph" className="mt-4">
          {project ? (
            <AttackGraph
              facts={project.facts}
              intents={project.intents}
              onNodeClick={setSelected}
            />
          ) : projectLoading ? (
            <Skeleton className="h-72 rounded-xl" />
          ) : (
            <div className="glass-card flex h-72 items-center justify-center rounded-xl text-sm text-muted-foreground">
              {t("cd.graph.none")}
            </div>
          )}
          <p className="mt-2 text-[12px] text-muted-foreground/70">
            {t("cd.graph.hint")}
          </p>
        </TabsContent>

        <TabsContent value="timeline" className="mt-4">
          <div className="glass-card rounded-xl p-4">
            <div className="flex items-center justify-between">
              <h2 className="section-title font-mono text-sm font-semibold">{t("cd.timeline.title")}</h2>
              <div className="flex gap-2">
                <Button variant="ghost" size="sm" className="h-7 font-mono text-xs" onClick={copyTimeline} disabled={!timeline}>
                  <Copy className="size-3.5" />
                  {t("cd.timeline.copy")}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-7 font-mono text-xs"
                  onClick={() => downloadExport("timeline")}
                >
                  <Download className="size-3.5" />
                  {t("cd.timeline.download")}
                </Button>
              </div>
            </div>
            <pre className="mt-3 max-h-[520px] overflow-auto whitespace-pre-wrap text-[12px] leading-relaxed text-muted-foreground">
              {timeline ?? t("cd.loading")}
            </pre>
          </div>
        </TabsContent>

        <TabsContent value="activity" className="mt-4">
          <Card className="glass-card flex max-h-[560px] flex-col rounded-xl p-5">
            {feed.length === 0 ? (
              <p className="py-8 text-center text-xs text-muted-foreground/70">{t("cd.feed.empty")}</p>
            ) : (
              <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
                {feed.map((event) => (
                  <div key={event.id} className="flex items-start gap-2.5">
                    <span className={cn("mt-1.5 size-1.5 shrink-0 rounded-full", eventDot(event.kind))} />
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
            )}
          </Card>
        </TabsContent>

        <TabsContent value="hints" className="mt-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="glass-card rounded-xl p-5">
              <h2 className="section-title font-mono text-sm font-semibold">{t("cd.hints.injected")}</h2>
              {!project || project.hints.length === 0 ? (
                <p className="py-8 text-center text-xs text-muted-foreground/70">
                  {t("cd.hints.empty")}
                </p>
              ) : (
                <div className="mt-3 space-y-2">
                  {project.hints.map((hint) => (
                    <div key={hint.id} className="rounded-lg border border-border/60 bg-background/40 p-3">
                      <div className="flex items-center justify-between font-mono text-[11px] text-muted-foreground">
                        <span>
                          {hint.id} · {hint.creator}
                        </span>
                        <span>{clockOf(hint.created_at)}</span>
                      </div>
                      <p className="mt-1.5 whitespace-pre-wrap text-[12px] leading-relaxed">
                        {hint.content}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </Card>
            <Card className="glass-card flex flex-col rounded-xl p-5">
              <h2 className="section-title font-mono text-sm font-semibold">{t("cd.hints.new")}</h2>
              <p className="mt-1 text-xs text-muted-foreground">
                {t("cd.hints.desc")}
              </p>
              <Textarea
                value={hintText}
                onChange={(event) => setHintText(event.target.value)}
                placeholder={t("cd.hints.placeholder")}
                className="mt-3 min-h-28 font-mono text-xs"
              />
              {workingIntentCount > 0 && challenge.status === "running" && (
                <p className="mt-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-amber-300">
                  {t("cd.hint.runningNote", { n: workingIntentCount })}
                </p>
              )}
              <div className="mt-3 flex flex-wrap justify-end gap-2">
                {workingIntentCount > 0 && challenge.status === "running" && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={savingHint || !hintText.trim() || !projectId}
                    onClick={injectHintAndPivot}
                  >
                    {savingHint ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Zap className="size-3.5" />
                    )}
                    {t("cd.hint.injectInterrupt")}
                  </Button>
                )}
                <Button
                  size="sm"
                  disabled={savingHint || !hintText.trim() || !projectId}
                  onClick={injectHint}
                >
                  {savingHint ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <MessageSquarePlus className="size-3.5" />
                  )}
                  {t("cd.hints.inject")}
                </Button>
              </div>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="writeup" className="mt-4">
          <WriteupPanel challengeId={challenge.id} solved={challenge.status === "solved"} />
        </TabsContent>

        <TabsContent value="qa" className="mt-4">
          <QaPanel challengeId={challenge.id} />
        </TabsContent>

        <TabsContent value="detail" className="mt-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="glass-card rounded-xl p-5">
              <div className="flex items-center justify-between">
                <h2 className="section-title font-mono text-sm font-semibold">{t("cd.detail.info")}</h2>
                <Button
                  size="sm"
                  className="font-mono text-xs"
                  disabled={acting !== null || !draft}
                  onClick={saveDetail}
                >
                  {acting === "save" ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Check className="size-3.5" />
                  )}
                  {t("cd.detail.save")}
                </Button>
              </div>
              {draft && (
                <div className="mt-4 space-y-4">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-2">
                      <Label htmlFor="detail-title">{t("cd.detail.title")}</Label>
                      <Input
                        id="detail-title"
                        value={draft.title}
                        onChange={(event) =>
                          setDraft({ ...draft, title: event.target.value })
                        }
                        className="font-mono text-xs"
                      />
                    </div>
                    <div className="space-y-2">
                      <Label>{t("cd.detail.category")}</Label>
                      <Select
                        value={draft.category}
                        onValueChange={(value) =>
                          setDraft({ ...draft, category: value as ChallengeCategory })
                        }
                      >
                        <SelectTrigger className="w-full font-mono text-xs">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {ALL_CATEGORIES.map((category) => (
                            <SelectItem key={category} value={category}>
                              {t(`cat.${category}`)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-2">
                      <Label htmlFor="detail-difficulty">{t("cd.detail.difficulty")}</Label>
                      <Input
                        id="detail-difficulty"
                        type="number"
                        min={0}
                        max={10}
                        value={draft.difficulty}
                        onChange={(event) =>
                          setDraft({ ...draft, difficulty: Number(event.target.value) })
                        }
                        className="font-mono text-xs"
                      />
                    </div>
                    <div className="space-y-2">
                      <Label htmlFor="detail-points">{t("cd.detail.points")}</Label>
                      <Input
                        id="detail-points"
                        type="number"
                        min={0}
                        value={draft.points}
                        onChange={(event) =>
                          setDraft({ ...draft, points: Number(event.target.value) })
                        }
                        className="font-mono text-xs"
                      />
                    </div>
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="detail-description">{t("cd.detail.description")}</Label>
                    <Textarea
                      id="detail-description"
                      value={draft.description}
                      onChange={(event) =>
                        setDraft({ ...draft, description: event.target.value })
                      }
                      className="min-h-28 font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="detail-env">{t("cd.detail.env")}</Label>
                    <Input
                      id="detail-env"
                      value={draft.env_url}
                      onChange={(event) => setDraft({ ...draft, env_url: event.target.value })}
                      className="font-mono text-xs"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="detail-goal">{t("cd.detail.goal")}</Label>
                    <Textarea
                      id="detail-goal"
                      value={draft.goal_text}
                      onChange={(event) => setDraft({ ...draft, goal_text: event.target.value })}
                      className="min-h-16 font-mono text-xs"
                    />
                  </div>
                  <p className="text-[12px] text-muted-foreground/70">
                    {t("cd.detail.hintNote")}
                  </p>
                </div>
              )}
            </Card>

            <Card className="glass-card rounded-xl p-5">
              <h2 className="section-title font-mono text-sm font-semibold">{t("cd.detail.project")}</h2>
              {project ? (
                <div className="mt-3 space-y-2 font-mono text-xs text-muted-foreground">
                  <div>{t("cd.detail.projectId")}{project.project.id}</div>
                  <div>{t("cd.detail.status")}{project.project.status}</div>
                  <div>
                    {t("cd.detail.size")}
                    {t("ch.card.graphStats", {
                      f: project.facts.length,
                      i: project.intents.length,
                      h: project.hints.length,
                    })}
                  </div>
                  <div className="pt-3">
                    <div className="mb-2 text-foreground">origin</div>
                    <p className="whitespace-pre-wrap rounded-lg border border-primary/30 bg-primary/5 p-3 leading-relaxed">
                      {project.facts.find((f) => f.id === "origin")?.description}
                    </p>
                    <div className="mb-2 mt-4 text-foreground">goal</div>
                    <p className="whitespace-pre-wrap rounded-lg border border-success/30 bg-success/5 p-3 leading-relaxed">
                      {project.facts.find((f) => f.id === "goal")?.description}
                    </p>
                  </div>
                  <div className="flex gap-2 pt-4">
                    <Button
                      variant="outline"
                      size="sm"
                      className="font-mono text-xs"
                      onClick={() => downloadExport("yaml")}
                    >
                      <Download className="size-3.5" />
                      {t("cd.detail.exportYaml")}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      className="font-mono text-xs"
                      onClick={() => downloadExport("timeline")}
                    >
                      <Download className="size-3.5" />
                      {t("cd.detail.exportTimeline")}
                    </Button>
                  </div>
                </div>
              ) : (
                <p className="py-8 text-center text-xs text-muted-foreground/70">{t("cd.detail.noProject")}</p>
              )}
            </Card>

            {usage && usage.calls > 0 && (
              <Card className="glass-card rounded-xl p-5 lg:col-span-2">
                <h2 className="section-title font-mono text-sm font-semibold">{t("cd.usage.title")}</h2>
                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-5">
                  {[
                    { label: t("cd.usage.calls"), value: String(usage.calls) },
                    { label: t("cd.usage.in"), value: usage.input_tokens.toLocaleString() },
                    { label: t("cd.usage.out"), value: usage.output_tokens.toLocaleString() },
                    { label: t("cd.usage.cache"), value: usage.cache_read_tokens.toLocaleString() },
                    {
                      label: t("cd.usage.cost"),
                      value: usage.cost_usd > 0 ? `$${usage.cost_usd.toFixed(4)}` : "—",
                    },
                  ].map((stat) => (
                    <div
                      key={stat.label}
                      className="rounded-lg border border-border/60 bg-background/40 px-3 py-2.5"
                    >
                      <div className="font-mono text-[11px] text-muted-foreground">{stat.label}</div>
                      <div className="mt-1 font-mono text-sm font-semibold text-primary">{stat.value}</div>
                    </div>
                  ))}
                </div>
                <p className="mt-2 text-[12px] text-muted-foreground/70">
                  {t("cd.usage.note")}
                </p>
              </Card>
            )}
          </div>
        </TabsContent>

        <TabsContent value="files" className="mt-4">
          <div className="grid gap-5 lg:grid-cols-2">
            <AttachmentsCard challengeId={challenge.id} />
            <WorkspaceCard challengeId={challenge.id} />
          </div>
        </TabsContent>
      </Tabs>

      <NodeDetailDrawer
        selected={selected}
        projectId={projectId}
        onClose={handleCloseDrawer}
        onHintInjected={refreshAll}
      />
      <LiveProcessSheet
        projectId={projectId}
        title={challenge?.title}
        open={liveOpen}
        onOpenChange={setLiveOpen}
      />
    </div>
  );
}
