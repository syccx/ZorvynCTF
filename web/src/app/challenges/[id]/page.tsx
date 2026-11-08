"use client";

import * as React from "react";
import { createPortal } from "react-dom";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import useSWR from "swr";
import { toast } from "sonner";
import {
  ArrowLeft,
  Bell,
  Check,
  Container,
  Copy,
  CornerDownLeft,
  Download,
  Flag,
  History,
  Loader2,
  MessageSquarePlus,
  Pause,
  Play,
  RotateCcw,
  ScanSearch,
  Send,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerHeader,
  DrawerTitle,
} from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { LiveProcessSheet } from "@/components/live-process";
import { WriteupPanel } from "@/components/challenges/writeup-panel";
import { QaPanel } from "@/components/challenges/qa-panel";
import { AttachmentsCard } from "@/components/challenges/attachments-card";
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
  createChallengeFlag,
  createHint,
  deleteChallenge,
  fetchChallenge,
  fetchChallengeFlags,
  fetchEvents,
  fetchFlagCandidates,
  fetchPlatformConfig,
  fetchProject,
  fetchProjectExport,
  fetchUsageStats,
  requestContainerCleanup,
  restartChallenge,
  submitFlagToPlatform,
  updateChallenge,
  updateChallengeStatus,
  type ChallengeCategory,
  type FlagResult,
} from "@/lib/cairn";
import { ALL_CATEGORIES, CATEGORY_META, STATUS_META } from "@/lib/categories";
import { clockOf, eventDot, eventLabelKey, eventSummary } from "@/lib/events";
import { useLang } from "@/lib/i18n";
import { useEventStream } from "@/lib/use-event-stream";
import type { SelectedEntity } from "@/components/challenges/attack-graph";
import { IntentProcessTrail } from "@/components/challenges/intent-process-trail";

// react-flow + dagre 只有攻击图 tab 需要，懒加载削减详情页首屏体积。
const AttackGraph = dynamic(
  () =>
    import("@/components/challenges/attack-graph").then((m) => m.AttackGraph),
  {
    ssr: false,
    loading: () => <Skeleton className="h-72 rounded-xl" />,
  },
);

const TAB_VALUES = ["graph", "timeline", "activity", "hints", "qa", "writeup", "detail"] as const;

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

  const { data: challenge, error, isLoading, mutate: mutateChallenge } = useSWR(
    challengeId ? ["challenge", challengeId] : null,
    () => fetchChallenge(challengeId),
    { refreshInterval: 5000 },
  );
  const projectId = challenge?.project_id ?? null;

  const {
    data: project,
    isLoading: projectLoading,
    mutate: mutateProject,
  } = useSWR(
    projectId ? ["project", projectId] : null,
    () => fetchProject(projectId!),
    { refreshInterval: 5000 },
  );
  const { data: flags, mutate: mutateFlags } = useSWR(
    challengeId ? ["flags", challengeId] : null,
    () => fetchChallengeFlags(challengeId),
  );
  // Agent 打出 flag 时自动浮出候选条；已记录的 flag 由后端排除。
  const { data: candidates, mutate: mutateCandidates } = useSWR(
    challengeId ? ["flag-candidates", challengeId] : null,
    () => fetchFlagCandidates(challengeId),
    { refreshInterval: 8000 },
  );
  const { data: events, mutate: mutateEvents } = useSWR(
    projectId ? ["events-project", projectId] : null,
    // 高频 task.output 由「实时过程」抽屉单独消费，动态 tab 只看状态流。
    () => fetchEvents({ project_id: projectId!, limit: 100, latest: true, exclude_kind: "task.output" }),
    { refreshInterval: 5000 },
  );
  const { data: timeline } = useSWR(
    projectId ? ["timeline", projectId] : null,
    () => fetchProjectExport(projectId!, "timeline"),
  );
  // 本题 agent 的 token 消耗（dispatcher 从 claude result 消息采样上报）。
  const { data: usage, mutate: mutateUsage } = useSWR(
    projectId ? ["usage-project", projectId] : null,
    () => fetchUsageStats({ projectId: projectId! }),
    { refreshInterval: 15000 },
  );

  // SSE 实时推送：任务事件到达即刷新本题各数据面（图/动态/候选/用量），
  // 轮询间隔保持不变、只作为断线兜底。task.output 仍走抽屉自己的通道。
  const refreshRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  const { data: platformBound } = useSWR(
    challenge ? ["platform-config", challenge.competition_id] : null,
    () => fetchPlatformConfig(challenge!.competition_id),
    { revalidateOnFocus: false },
  );
  useEventStream({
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

  const [selected, setSelected] = React.useState<SelectedEntity | null>(null);
  const [flagInput, setFlagInput] = React.useState("");
  const [flagBusy, setFlagBusy] = React.useState<FlagResult | null>(null);
  const [platformBusy, setPlatformBusy] = React.useState(false);
  const [notifyState, setNotifyState] = React.useState<string>(
    typeof Notification === "undefined" ? "denied" : Notification.permission,
  );
  const [flagHistOpen, setFlagHistOpen] = React.useState(false);
  const [flagHistPos, setFlagHistPos] = React.useState<{ top: number; right: number } | null>(null);

  // 面板按打开瞬间的坐标定位：页面滚动或改窗口大小会漂移，直接收起最稳。
  React.useEffect(() => {
    if (!flagHistOpen) return;
    const close = () => setFlagHistOpen(false);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [flagHistOpen]);
  const [acting, setActing] = React.useState<string | null>(null);
  const [liveOpen, setLiveOpen] = React.useState(false);
  const [hintText, setHintText] = React.useState("");
  const [savingHint, setSavingHint] = React.useState(false);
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

  function refreshAll() {
    mutateProject();
    mutateFlags();
    mutateEvents();
  }

  async function recordFlag(result: FlagResult) {
    const candidate = flagInput.trim();
    if (!candidate) {
      toast.error(t("cd.flag.needInput"));
      return;
    }
    const duplicate = flags?.find((flag) => flag.flag === candidate);
    if (duplicate && duplicate.result === result) {
      toast.info(t("cd.flag.dup"), {
        description: `${duplicate.flag} · ${
          duplicate.result === "correct"
            ? t("cd.flag.dupCorrect")
            : duplicate.result === "wrong"
              ? t("cd.flag.dupWrong")
              : t("cd.flag.dupPending")
        }`,
      });
      return;
    }
    setFlagBusy(result);
    try {
      await createChallengeFlag(challengeId, { flag: candidate, result });
      toast.success(
        result === "correct"
          ? t("cd.flag.recordedCorrect")
          : result === "wrong"
            ? t("cd.flag.recordedWrong")
            : t("cd.flag.recorded"),
        result === "correct" ? { description: t("cd.flag.wpHint") } : undefined,
      );
      setFlagInput("");
      mutateFlags();
      mutateChallenge();
      refreshAll();
    } catch (err) {
      toast.error(t("cd.flag.recordFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setFlagBusy(null);
    }
  }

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

  // 把 flag（输入框里的，缺省用最新已验证记录）回传到绑定的 CTFd/GZCTF。
  async function submitToPlatform() {
    setPlatformBusy(true);
    try {
      const result = await submitFlagToPlatform(
        challengeId,
        flagInput.trim() || undefined,
      );
      if (result.ok) {
        toast.success(t("ch.platform.submitOk"), {
          description: result.detail || undefined,
        });
      } else {
        toast.warning(t("ch.platform.submitWrong"), {
          description: result.detail || result.status,
        });
      }
    } catch (err) {
      toast.error(t("ch.platform.submitFail"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setPlatformBusy(false);
    }
  }

  async function enableDesktopNotifications() {
    if (typeof Notification === "undefined") {
      toast.info(t("ch.notify.desktopUnsupported"));
      return;
    }
    if (Notification.permission === "granted") {
      toast.info(t("ch.notify.desktopOn"));
      return;
    }
    const permission = await Notification.requestPermission();
    if (permission === "granted") {
      toast.success(t("ch.notify.desktopOn"));
    } else {
      toast.warning(t("ch.notify.desktopBlocked"));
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
              className="font-mono text-xs"
              disabled={acting !== null}
              title={t("ch.card.container")}
              onClick={() =>
                run(
                  "container",
                  () => requestContainerCleanup(challenge.id),
                  t("ch.toast.containerCleaned"),
                )
              }
            >
              {acting === "container" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Container className="size-3.5" />
              )}
              {t("cd.deleteContainer")}
            </Button>
          )}
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-destructive"
            aria-label={t("cd.delete")}
            disabled={acting !== null}
            onClick={() => {
              toast(t("ch.toast.confirmDelete", { title: challenge.title }), {
                action: {
                  label: t("c.delete"),
                  onClick: async () => {
                    try {
                      await deleteChallenge(challenge.id);
                      toast.success(t("ch.toast.deleted"));
                      router.push("/challenges");
                    } catch (err) {
                      toast.error(t("ch.toast.deleteFailed"), {
                        description: err instanceof Error ? err.message : String(err),
                      });
                    }
                  },
                },
              });
            }}
          >
            {acting === "delete" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Trash2 className="size-3.5" />
            )}
          </Button>
        </div>
      </div>

      {/* Flag 提交区：输入行只留「输入 / 提交 / 记录徽章」，历史记录收进下拉面板，避免挤占 */}
      <Card className="glass-card mt-4 flex flex-col gap-3 rounded-xl p-4">
        <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <Flag className="size-4 shrink-0 text-success/80" />
            <Input
              value={flagInput}
              onChange={(event) => setFlagInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && flagBusy === null) void recordFlag("correct");
              }}
              placeholder={t("cd.flagPlaceholder")}
              className="min-w-0 font-mono text-xs"
            />
          </div>
          <div className="flex shrink-0 gap-2">
            {platformBound && platformBound.platform !== "none" && (
              <Button
                size="sm"
                variant="outline"
                className="border-primary/40 bg-primary/10 font-mono text-xs text-primary hover:bg-primary/20"
                disabled={flagBusy !== null}
                title={
                  flagInput.trim()
                    ? t("ch.platform.submitFlag")
                    : `${t("ch.platform.submitFlag")}（${t("cd.flagPlaceholder")}）`
                }
                onClick={() => void submitToPlatform()}
              >
                {platformBusy ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Send className="size-3.5" />
                )}
                {t("ch.platform.submitFlag")}
              </Button>
            )}
            <Button
              size="sm"
              variant="outline"
              className="border-success/40 bg-success/10 font-mono text-xs text-success hover:bg-success/20"
              disabled={flagBusy !== null}
              onClick={() => recordFlag("correct")}
            >
              {flagBusy === "correct" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Check className="size-3.5" />
              )}
              {t("ev.flag.correct")}
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="border-destructive/40 bg-destructive/10 font-mono text-xs text-destructive hover:bg-destructive/20"
              disabled={flagBusy !== null}
              onClick={() => recordFlag("wrong")}
            >
              {flagBusy === "wrong" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <X className="size-3.5" />
              )}
              {t("ev.flag.wrong")}
            </Button>
          </div>
          {notifyState !== "granted" && (
            <button
              type="button"
              onClick={() => {
                void enableDesktopNotifications().then(() => {
                  if (typeof Notification !== "undefined") {
                    setNotifyState(Notification.permission);
                  }
                });
              }}
              title={t("ch.notify.enableDesktop")}
              className="shrink-0 rounded-full border border-border/60 bg-muted/40 px-2.5 py-1.5 font-mono text-[11px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
            >
              <span className="flex items-center gap-1.5">
                <Bell className="size-3" />
                {t("ch.notify.enableDesktop")}
              </span>
            </button>
          )}
          {flags && flags.length > 0 && (
            <button
              type="button"
              onClick={(event) => {
                const rect = event.currentTarget.getBoundingClientRect();
                setFlagHistPos({ top: rect.bottom + 8, right: window.innerWidth - rect.right });
                setFlagHistOpen((open) => !open);
              }}
              title={t("cd.flag.hist")}
              className={cn(
                "shrink-0 rounded-full border px-2.5 py-1.5 font-mono text-[11px] transition-colors",
                flagHistOpen
                  ? "border-primary/60 bg-primary/10 text-primary"
                  : "border-border/60 bg-muted/40 text-muted-foreground hover:border-primary/40 hover:text-foreground",
              )}
            >
              <span className="flex items-center gap-1.5">
                <History className="size-3" />
                <span className="text-success">✓{flags.filter((f) => f.result === "correct").length}</span>
                <span className="text-destructive">✕{flags.filter((f) => f.result === "wrong").length}</span>
              </span>
            </button>
          )}
        </div>
        {/* 历史面板 Portal 到 body：卡片 backdrop-filter 会创建层叠上下文，
            普通绝对定位会被下方 Tabs 区盖住；挂到 body 才能浮在最上层。 */}
        {flagHistOpen && flags && flags.length > 0 && flagHistPos && createPortal(
          <>
            {/* 透明遮罩：点面板外任意处收起 */}
            <div className="fixed inset-0 z-[60]" onClick={() => setFlagHistOpen(false)} />
            <div
              className="fixed z-[70] w-72 overflow-hidden rounded-lg border border-border/70 bg-popover shadow-[0_18px_44px_-18px_oklch(0.06_0.02_250/90%)] sm:w-80"
              style={{ top: flagHistPos.top, right: flagHistPos.right }}
            >
              <div className="flex items-center gap-1.5 border-b border-border/50 px-3 py-2 font-mono text-[11px] text-muted-foreground">
                <History className="size-3" />
                {t("cd.flag.hist")} · {flags.length}
              </div>
              <div className="max-h-64 overflow-y-auto">
                {[...flags].reverse().map((flag) => (
                  <button
                    key={flag.id}
                    type="button"
                    title={t("cd.flag.histRefill")}
                    onClick={() => {
                      setFlagInput(flag.flag);
                      setFlagHistOpen(false);
                      toast.info(t("cd.candidates.filled"), { description: flag.flag });
                    }}
                    className="flex w-full items-start gap-2 border-b border-border/40 px-3 py-2 text-left transition-colors last:border-b-0 hover:bg-primary/5"
                  >
                    {flag.result === "correct" ? (
                      <Check className="mt-0.5 size-3.5 shrink-0 text-success" />
                    ) : flag.result === "wrong" ? (
                      <X className="mt-0.5 size-3.5 shrink-0 text-destructive" />
                    ) : (
                      <span className="mt-0.5 size-3.5 shrink-0 rounded-full border border-border bg-muted/40" />
                    )}
                    <span className="min-w-0 flex-1 break-all font-mono text-[12px] leading-relaxed text-foreground">
                      {flag.flag}
                    </span>
                    <span className="shrink-0 pt-0.5 font-mono text-[10px] text-muted-foreground/60">
                      {clockOf(flag.created_at)}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          </>,
          document.body,
        )}
        {candidates && candidates.length > 0 && (
          <div className="w-full rounded-lg border border-primary/30 bg-primary/5 p-2.5">
            <div className="flex items-center gap-1.5 font-mono text-[11px] text-primary">
              <ScanSearch className="size-3.5" />
              {t("cd.candidates.banner")}
            </div>
            <div className="mt-2 space-y-1.5">
              {candidates.map((candidate, index) => (
                <button
                  key={candidate.flag}
                  type="button"
                  title={t("cd.candidates.title")}
                  onClick={() => {
                    setFlagInput(candidate.flag);
                    toast.info(t("cd.candidates.filled"), {
                      description: t("cd.candidates.filledHint"),
                    });
                  }}
                  className="flex w-full items-center gap-2.5 rounded-md border border-primary/25 bg-background/60 px-2.5 py-2 text-left transition-colors hover:border-primary/60 hover:bg-primary/10"
                >
                  <span className="flex size-5 shrink-0 items-center justify-center rounded border border-primary/40 bg-primary/10 font-mono text-[10px] text-primary">
                    {index + 1}
                  </span>
                  <span className="min-w-0 flex-1 break-all font-mono text-[12px] leading-relaxed text-foreground">
                    {candidate.flag}
                  </span>
                  <span className="shrink-0 rounded-full border border-border/60 bg-muted/40 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
                    {candidate.source}
                  </span>
                  <span className="hidden shrink-0 font-mono text-[10px] text-muted-foreground/70 sm:inline">
                    {clockOf(candidate.found_at)}
                  </span>
                  <span className="flex shrink-0 items-center gap-0.5 rounded border border-primary/40 bg-primary/10 px-1.5 py-0.5 font-mono text-[10px] text-primary">
                    <CornerDownLeft className="size-2.5" />
                    {t("cd.candidates.fill")}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}
      </Card>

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
          <Card className="glass-card max-h-[560px] rounded-xl p-5">
            {feed.length === 0 ? (
              <p className="py-8 text-center text-xs text-muted-foreground/70">{t("cd.feed.empty")}</p>
            ) : (
              <div className="space-y-2.5">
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
              <Button
                className="mt-3 self-end"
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

            <AttachmentsCard challengeId={challenge.id} />
          </div>
        </TabsContent>
      </Tabs>

      <Drawer
        open={selected !== null}
        onOpenChange={(open) => !open && setSelected(null)}
        direction="right"
      >
        <DrawerContent className="w-full max-w-md overflow-y-auto p-0">
          {selected && (
            <>
              <DrawerHeader className="px-6 pt-6">
                <DrawerTitle className="font-mono">
                  {selected.kind === "fact"
                    ? t("cd.drawer.fact", { id: selected.data.id })
                    : t("cd.drawer.intent", { id: selected.data.id })}
                </DrawerTitle>
                <DrawerDescription>
                  {selected.kind === "fact"
                    ? t("cd.drawer.factDesc")
                    : t("cd.drawer.intentDesc")}
                </DrawerDescription>
              </DrawerHeader>
              <div className="space-y-4 px-6 pb-8">
                <div className="rounded-lg border border-border/60 bg-background/40 p-3">
                  <p className="whitespace-pre-wrap font-mono text-xs leading-relaxed">
                    {selected.data.description}
                  </p>
                </div>
                {selected.kind === "intent" && (
                  <div className="space-y-1 font-mono text-[12px] text-muted-foreground">
                    <div>from: {selected.data.from.join(", ")}</div>
                    <div>to: {selected.data.to ?? t("cd.drawer.unconcluded")}</div>
                    <div>creator: {selected.data.creator}</div>
                    <div>
                      worker:{" "}
                      {selected.data.worker
                        ? `${selected.data.worker}${!selected.data.concluded_at ? t("cd.drawer.running") : ""}`
                        : t("cd.drawer.unclaimed")}
                    </div>
                    <div>created: {clockOf(selected.data.created_at)}</div>
                    {selected.data.concluded_at && (
                      <div>concluded: {clockOf(selected.data.concluded_at)}</div>
                    )}
                  </div>
                )}
                {selected.kind === "intent" && projectId && (
                  <div className="space-y-2">
                    <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                      {t("cd.drawer.process")}
                    </p>
                    <p className="text-[11px] text-muted-foreground/80">
                      {t("cd.drawer.processDesc")}
                    </p>
                    <IntentProcessTrail
                      projectId={projectId}
                      intentId={selected.data.id}
                      windowStart={selected.data.dispatched_at ?? null}
                      windowEnd={selected.data.concluded_at ?? null}
                    />
                  </div>
                )}
              </div>
            </>
          )}
        </DrawerContent>
      </Drawer>
      <LiveProcessSheet
        projectId={projectId}
        title={challenge?.title}
        open={liveOpen}
        onOpenChange={setLiveOpen}
      />
    </div>
  );
}
