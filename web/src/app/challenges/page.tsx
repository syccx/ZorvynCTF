"use client";

import * as React from "react";
import { Suspense } from "react";
import useSWR from "swr";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowLeft,
  ClipboardList,
  FileUp,
  Pause,
  Play,
  Plug,
  Plus,
  Search,
  Target,
  Trophy,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  bulkUpdateCompetitionChallengesStatus,
  fetchChallenges,
  fetchCompetitions,
  type ChallengeStatus,
  type CompetitionSummary,
} from "@/lib/cairn";
import { STATUS_META } from "@/lib/categories";
import { useLang } from "@/lib/i18n";
import {
  DispatcherBanner,
  useDispatcherStatus,
} from "@/components/dispatcher-status";
import { CategoryTabs, type CategoryTabValue } from "@/components/challenges/category-tabs";
import { ChallengeCard } from "@/components/challenges/challenge-card";
import { ChallengeWizard } from "@/components/challenges/challenge-wizard";
import { CompetitionCard } from "@/components/challenges/competition-card";
import { CompetitionDialog } from "@/components/challenges/competition-dialog";
import { ImportDialog } from "@/components/challenges/import-dialog";
import { PlatformDialog } from "@/components/challenges/platform-dialog";
import { LiveProcessSheet } from "@/components/live-process";
import { useEventStream, useFlagAlerts } from "@/lib/use-event-stream";

export default function ChallengesPage() {
  return (
    <Suspense
      fallback={
        <div className="animate-page-enter mx-auto max-w-6xl">
          <Skeleton className="h-40 rounded-xl" />
        </div>
      }
    >
      <ChallengesView />
    </Suspense>
  );
}

/** /challenges 无参数 = 赛事选择；?comp=<id> = 该比赛的题目墙。 */
function ChallengesView() {
  const searchParams = useSearchParams();
  const compId = searchParams.get("comp");
  const { data: competitions } = useSWR(
    "competitions",
    fetchCompetitions,
    { refreshInterval: 30000 },
  );

  if (!compId) return <CompetitionHub />;
  if (!competitions) {
    return (
      <div className="animate-page-enter mx-auto max-w-6xl">
        <Skeleton className="h-40 rounded-xl" />
      </div>
    );
  }
  const selected = competitions.find((c) => c.id === compId) ?? null;
  if (!selected) return <CompetitionHub />;
  return <ChallengeBoard competition={selected} />;
}

/* ------------------------------------------------------------------ */
/* 赛事选择页                                                           */
/* ------------------------------------------------------------------ */

function CompetitionHub() {
  const { t } = useLang();
  const router = useRouter();
  const {
    data: competitions,
    mutate: mutateCompetitions,
    error: competitionsError,
    isLoading,
  } = useSWR("competitions", fetchCompetitions, { refreshInterval: 30000 });
  const [createOpen, setCreateOpen] = React.useState(false);

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-mono text-lg font-bold">{t("ch.hub.title")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("ch.hub.subtitle")}
          </p>
        </div>
        <Button variant="outline" onClick={() => setCreateOpen(true)}>
          <Trophy className="size-4" />
          {t("ch.btn.newCompetition")}
        </Button>
      </div>

      <div className="mt-6">
        {competitionsError ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <p className="font-mono text-sm text-destructive">
              {t("ch.err.server")}
            </p>
            <p className="mt-2 text-xs text-muted-foreground">
              {t("ch.err.server.hint")}
            </p>
          </div>
        ) : isLoading ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-44 rounded-xl" />
            ))}
          </div>
        ) : !competitions || competitions.length === 0 ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <Trophy className="mx-auto size-10 text-muted-foreground/40" />
            <p className="mt-4 font-mono text-sm text-muted-foreground">
              {t("ch.empty.competitions")}
            </p>
            <p className="mt-1 text-xs text-muted-foreground/70">
              {t("ch.empty.competitions.hint")}
            </p>
            <Button
              onClick={() => setCreateOpen(true)}
              variant="outline"
              className="mt-5"
            >
              <Trophy className="size-4" />
              {t("ch.empty.competitions.btn")}
            </Button>
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {competitions.map((competition) => (
              <CompetitionCard
                key={competition.id}
                competition={competition}
                onChanged={() => mutateCompetitions()}
              />
            ))}
          </div>
        )}
      </div>

      <CompetitionDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreated={(id) => {
          mutateCompetitions();
          // 创建后直接进入该比赛的题目墙。
          router.push(`/challenges?comp=${id}`);
        }}
      />
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 单场比赛的题目墙                                                      */
/* ------------------------------------------------------------------ */

function ChallengeBoard({ competition }: { competition: CompetitionSummary }) {
  const { t } = useLang();
  const router = useRouter();
  const {
    data: challenges,
    mutate: mutateChallenges,
    error: challengesError,
    isLoading: challengesLoading,
  } = useSWR(
    ["challenges", competition.id],
    () => fetchChallenges(competition.id),
    // SSE 事件驱动即时刷新，轮询只做断线兜底。
    { refreshInterval: 30000 },
  );

  const [wizardOpen, setWizardOpen] = React.useState(false);
  const [importOpen, setImportOpen] = React.useState(false);
  const [platformOpen, setPlatformOpen] = React.useState(false);
  const [liveTarget, setLiveTarget] = React.useState<{
    projectId: string;
    title: string;
  } | null>(null);

  // SSE 实时推送：卡片墙节流刷新；task.finished 顺带检查 flag 候选发桌面通知。
  const refreshRef = React.useRef<ReturnType<typeof setTimeout> | null>(null);
  React.useEffect(() => {
    return () => {
      if (refreshRef.current) {
        clearTimeout(refreshRef.current);
        refreshRef.current = null;
      }
    };
  }, []);
  const scheduleRefresh = React.useCallback(() => {
    if (refreshRef.current) return;
    refreshRef.current = setTimeout(() => {
      refreshRef.current = null;
      mutateChallenges();
    }, 1500);
  }, [mutateChallenges]);
  const { onEvent: onFlagEvent } = useFlagAlerts(challenges);
  useEventStream({
    exclude_kind: "task.output",
    onEvent: (event) => {
      scheduleRefresh();
      onFlagEvent(event);
    },
  });

  // Card-wall filters: real competitions carry dozens of challenges.
  const [query, setQuery] = React.useState("");
  const [categoryTab, setCategoryTab] = React.useState<CategoryTabValue>("all");
  const [statusFilter, setStatusFilter] = React.useState<string>("all");
  const dispatcher = useDispatcherStatus();

  const categoryCounts = React.useMemo(() => {
    const counts: Partial<Record<CategoryTabValue, number>> = {
      all: challenges?.length ?? 0,
    };
    for (const challenge of challenges ?? []) {
      counts[challenge.category] = (counts[challenge.category] ?? 0) + 1;
    }
    return counts;
  }, [challenges]);

  const filtered = React.useMemo(() => {
    const keyword = query.trim().toLowerCase();
    return (challenges ?? []).filter((challenge) => {
      if (categoryTab !== "all" && challenge.category !== categoryTab)
        return false;
      if (statusFilter !== "all" && challenge.status !== statusFilter)
        return false;
      // 搜索覆盖标题、描述与靶机地址——按地址找题是高频路径。
      if (
        keyword &&
        !`${challenge.title} ${challenge.description ?? ""} ${challenge.env_url ?? ""}`
          .toLowerCase()
          .includes(keyword)
      )
        return false;
      return true;
    });
  }, [challenges, query, categoryTab, statusFilter]);
  const hasActiveFilter =
    query.trim() !== "" || categoryTab !== "all" || statusFilter !== "all";

  const bulkPool = React.useMemo(
    () => (hasActiveFilter ? filtered : (challenges ?? [])),
    [hasActiveFilter, filtered, challenges],
  );
  const runningCount = bulkPool.filter((c) => c.status === "running").length;
  const pausedCount = bulkPool.filter((c) => c.status === "paused").length;
  const solved = challenges?.filter((c) => c.status === "solved").length ?? 0;
  const total = challenges?.length ?? 0;

  // 批量暂停/恢复：筛选激活时精准作用于当前筛选集，否则作用于整场赛事。
  const [bulkAction, setBulkAction] = React.useState<"active" | "stopped" | null>(
    null,
  );
  const [bulkBusy, setBulkBusy] = React.useState(false);

  const bulkTargets = React.useMemo(() => {
    if (!bulkAction) return [];
    return bulkPool.filter((challenge) =>
      bulkAction === "stopped"
        ? challenge.status === "running"
        : challenge.status === "paused",
    );
  }, [bulkAction, bulkPool]);

  async function exportSolvedFlags() {
    const solvedItems = (challenges ?? []).filter((c) => c.status === "solved" && c.flag);
    if (solvedItems.length === 0) {
      toast.info(t("ch.exportFlagsEmpty"));
      return;
    }
    const header = "| 题目 | 分类 | 分值 | Flag |\n| :--- | :--- | ---: | :--- |";
    const rows = solvedItems.map((c) => {
      const title = c.title.replace(/\|/g, "\\|");
      const flag = (c.flag ?? "").replace(/\|/g, "\\|");
      return `| ${title} | ${c.category} | ${c.points} | \`${flag}\` |`;
    });
    const table = [header, ...rows].join("\n");
    try {
      await navigator.clipboard.writeText(table);
      toast.success(t("ch.exportFlagsCopied", { n: solvedItems.length }));
    } catch {
      toast.error(t("ch.toast.actionFailed"));
    }
  }

  async function runBulk() {
    if (!bulkAction || bulkTargets.length === 0) {
      setBulkAction(null);
      return;
    }
    const status = bulkAction;
    setBulkBusy(true);
    try {
      const result = await bulkUpdateCompetitionChallengesStatus(
        competition.id,
        status,
        hasActiveFilter ? bulkTargets.map((c) => c.id) : undefined,
      );
      if (result.updated === 0) {
        toast.info(t("ch.bulk.none"));
      } else {
        toast.success(
          status === "stopped"
            ? t("ch.toast.bulkDone", { n: result.updated })
            : t("ch.toast.bulkResumed", { n: result.updated }),
        );
      }
      mutateChallenges();
    } catch (error) {
      toast.error(t("ch.toast.actionFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setBulkBusy(false);
      setBulkAction(null);
    }
  }

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2 h-8 gap-1.5 font-mono text-xs text-muted-foreground"
        onClick={() => router.push("/challenges")}
      >
        <ArrowLeft className="size-3.5" />
        {t("ch.back")}
      </Button>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-mono text-lg font-bold">{competition.name}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {total > 0
              ? t("ch.subtitle.has", { solved, total })
              : t("ch.subtitle.empty")}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {solved > 0 && (
            <Button
              variant="outline"
              onClick={() => void exportSolvedFlags()}
              title={t("ch.exportFlags")}
            >
              <ClipboardList className="size-4" />
              {t("ch.exportFlags")}
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => setPlatformOpen(true)}
            title={t("ch.platform.title")}
          >
            <Plug className="size-4" />
            {t("ch.platform.title")}
          </Button>
          <Button variant="outline" onClick={() => setImportOpen(true)}>
            <FileUp className="size-4" />
            {t("ch.btn.import")}
          </Button>
          <Button onClick={() => setWizardOpen(true)}>
            <Plus className="size-4" />
            {t("ch.btn.newChallenge")}
          </Button>
        </div>
      </div>

      <DispatcherBanner
        status={dispatcher}
        showOffline={total > 0}
        className="mt-4"
      />

      <div className="mt-6">
        {challengesError ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <p className="font-mono text-sm text-destructive">
              {t("ch.err.load")}
            </p>
          </div>
        ) : challengesLoading ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-64 rounded-xl" />
            ))}
          </div>
        ) : total === 0 ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <Target className="mx-auto size-10 text-muted-foreground/40" />
            <p className="mt-4 font-mono text-sm text-muted-foreground">
              {competition.name} · {t("ch.empty.challenges")}
            </p>
            <p className="mt-1 text-xs text-muted-foreground/70">
              {t("ch.empty.challenges.hint")}
            </p>
            <div className="mt-5 flex justify-center gap-2">
              <Button variant="outline" onClick={() => setImportOpen(true)}>
                <FileUp className="size-4" />
                {t("ch.btn.import")}
              </Button>
              <Button onClick={() => setWizardOpen(true)}>
                <Plus className="size-4" />
                {t("ch.btn.newChallenge")}
              </Button>
            </div>
          </div>
        ) : (
          <>
            <div className="mb-4 h-1 overflow-hidden rounded-full bg-border/40">
              <div
                className="h-full rounded-full bg-primary transition-all"
                style={{ width: `${total ? (solved / total) * 100 : 0}%` }}
              />
            </div>
            <div className="mb-4 space-y-2">
              <CategoryTabs
                value={categoryTab}
                counts={categoryCounts}
                onChange={setCategoryTab}
              />
              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                  <Input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder={t("ch.search")}
                    className="h-9 w-52 pl-8 font-mono text-xs"
                  />
                </div>
                <Select value={statusFilter} onValueChange={setStatusFilter}>
                  <SelectTrigger className="h-9 w-32 font-mono text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">
                      {t("ch.filter.allStatus")}
                    </SelectItem>
                    {(Object.keys(STATUS_META) as ChallengeStatus[]).map(
                      (status) => (
                        <SelectItem key={status} value={status}>
                          {t(`status.${status}`)}
                        </SelectItem>
                      ),
                    )}
                  </SelectContent>
                </Select>
                {hasActiveFilter && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-9 font-mono text-xs text-muted-foreground"
                    onClick={() => {
                      setQuery("");
                      setCategoryTab("all");
                      setStatusFilter("all");
                    }}
                  >
                    {t("ch.filter.clear")}
                  </Button>
                )}
                {runningCount > 0 && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-9 font-mono text-xs"
                    onClick={() => setBulkAction("stopped")}
                  >
                    <Pause className="size-3.5" />
                    {hasActiveFilter
                      ? t("ch.bulk.filteredPause", { n: runningCount })
                      : t("ch.bulk.pause")}
                  </Button>
                )}
                {pausedCount > 0 && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-9 font-mono text-xs"
                    onClick={() => setBulkAction("active")}
                  >
                    <Play className="size-3.5" />
                    {hasActiveFilter
                      ? t("ch.bulk.filteredResume", { n: pausedCount })
                      : t("ch.bulk.resume")}
                  </Button>
                )}
                <span className="ml-auto font-mono text-[12px] text-muted-foreground">
                  {filtered.length}/{total}
                </span>
              </div>
            </div>
            {filtered.length === 0 ? (
              <div className="glass-card rounded-xl p-10 text-center">
                <p className="font-mono text-sm text-muted-foreground">
                  {t("ch.empty.filtered")}
                </p>
                <p className="mt-1 text-xs text-muted-foreground/70">
                  {t("ch.empty.filtered.hint")}
                </p>
              </div>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {filtered.map((challenge) => (
                  <ChallengeCard
                    key={challenge.id}
                    challenge={challenge}
                    onChanged={() => mutateChallenges()}
                    onOpenLive={(projectId, title) =>
                      setLiveTarget({ projectId, title })
                    }
                  />
                ))}
              </div>
            )}
          </>
        )}
      </div>

      <ChallengeWizard
        open={wizardOpen}
        onOpenChange={setWizardOpen}
        competitionId={competition.id}
        onSaved={() => mutateChallenges()}
      />
      <ImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        competitionId={competition.id}
        onSaved={() => mutateChallenges()}
      />
      <PlatformDialog
        competitionId={competition.id}
        open={platformOpen}
        onOpenChange={setPlatformOpen}
      />
      <LiveProcessSheet
        projectId={liveTarget?.projectId ?? null}
        title={liveTarget?.title}
        open={liveTarget !== null}
        onOpenChange={(open) => {
          if (!open) setLiveTarget(null);
        }}
      />

      <Dialog
        open={bulkAction !== null}
        onOpenChange={(open) => {
          if (!open) setBulkAction(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {bulkAction === "stopped"
                ? t("ch.bulk.pauseTitle")
                : t("ch.bulk.resumeTitle")}
            </DialogTitle>
            <DialogDescription>
              {bulkAction === "stopped"
                ? t("ch.bulk.pauseDesc", { n: bulkTargets.length })
                : t("ch.bulk.resumeDesc", { n: bulkTargets.length })}
            </DialogDescription>
          </DialogHeader>
          {bulkTargets.length > 0 && (
            <ul className="max-h-44 space-y-1 overflow-y-auto rounded-md border border-border/60 bg-muted/30 p-2.5 font-mono text-[12px] text-muted-foreground">
              {bulkTargets.slice(0, 8).map((challenge) => (
                <li key={challenge.id} className="truncate">
                  · {challenge.title}
                </li>
              ))}
              {bulkTargets.length > 8 && (
                <li className="text-muted-foreground/70">
                  {t("ch.bulk.more", { n: bulkTargets.length - 8 })}
                </li>
              )}
            </ul>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setBulkAction(null)}>
              {t("c.cancel")}
            </Button>
            <Button
              variant={bulkAction === "stopped" ? "destructive" : "default"}
              disabled={bulkBusy || bulkTargets.length === 0}
              onClick={runBulk}
            >
              {bulkAction === "stopped" ? t("ch.card.pause") : t("ch.card.resume")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
