"use client";

import * as React from "react";
import { Suspense } from "react";
import useSWR from "swr";
import { useRouter, useSearchParams } from "next/navigation";
import { toast } from "sonner";
import {
  Archive,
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
  fetchCompetitionContainers,
  fetchCompetitions,
  type ChallengeStatus,
  type CompetitionSummary,
} from "@/lib/zorvyn";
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

type HubArchiveFilter = "active" | "archived" | "all";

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
  const [archiveFilter, setArchiveFilter] = React.useState<HubArchiveFilter>("active");
  const [hubQuery, setHubQuery] = React.useState("");

  const counts = React.useMemo(() => {
    const list = competitions ?? [];
    let active = 0;
    let archived = 0;
    for (const c of list) {
      if (c.archived_at) archived += 1;
      else active += 1;
    }
    return { active, archived, all: list.length };
  }, [competitions]);

  const visibleCompetitions = React.useMemo(() => {
    const keyword = hubQuery.trim().toLowerCase();
    return (competitions ?? []).filter((c) => {
      const isArchived = Boolean(c.archived_at);
      if (archiveFilter === "active" && isArchived) return false;
      if (archiveFilter === "archived" && !isArchived) return false;
      if (
        keyword &&
        !`${c.name} ${c.id} ${c.notes ?? ""} ${c.flag_prefix ?? ""}`
          .toLowerCase()
          .includes(keyword)
      ) {
        return false;
      }
      return true;
    });
  }, [competitions, archiveFilter, hubQuery]);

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

      {!competitionsError && !isLoading && competitions && competitions.length > 0 && (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center gap-1 rounded-lg border border-border/50 bg-muted/20 p-1">
            {(
              [
                ["active", t("ch.hub.tab.active"), counts.active],
                ["archived", t("ch.hub.tab.archived"), counts.archived],
                ["all", t("ch.hub.tab.all"), counts.all],
              ] as const
            ).map(([key, label, count]) => {
              const selected = archiveFilter === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setArchiveFilter(key)}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-mono text-xs transition-colors ${
                    selected
                      ? "bg-background text-foreground shadow-sm"
                      : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {key === "archived" && <Archive className="size-3" />}
                  <span>{label}</span>
                  <span
                    className={`rounded px-1.5 py-0.2 text-[10.5px] tabular-nums ${
                      selected
                        ? "bg-primary/15 text-primary"
                        : "bg-muted/60 text-muted-foreground/80"
                    }`}
                  >
                    {count}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={hubQuery}
              onChange={(e) => setHubQuery(e.target.value)}
              placeholder={t("ch.hub.search")}
              className="h-8 pl-8 font-mono text-xs"
            />
          </div>
        </div>
      )}

      <div className="mt-5">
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
              <Skeleton key={i} className="h-56 rounded-xl" />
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
        ) : visibleCompetitions.length === 0 ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <Archive className="mx-auto size-9 text-muted-foreground/40" />
            <p className="mt-3 font-mono text-sm text-muted-foreground">
              {hubQuery.trim()
                ? t("ch.hub.empty.search")
                : archiveFilter === "archived"
                  ? t("ch.hub.empty.archived")
                  : t("ch.hub.empty.active")}
            </p>
            {!hubQuery.trim() && (
              <p className="mt-1 text-xs text-muted-foreground/70">
                {archiveFilter === "archived"
                  ? t("ch.hub.empty.archived.hint")
                  : t("ch.hub.empty.active.hint")}
              </p>
            )}
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {visibleCompetitions.map((competition) => (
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
  const { data: compContainers, mutate: mutateCompContainers } = useSWR(
    ["comp-containers", competition.id],
    () => fetchCompetitionContainers(competition.id),
    { refreshInterval: 15000, revalidateOnFocus: false },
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

      <div className="gem-card gem-cover mt-2 overflow-hidden rounded-xl p-5">
        <div
          aria-hidden
          className="gem-facet-sheen pointer-events-none absolute inset-0 opacity-75"
        />
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 opacity-[0.04] dark:opacity-[0.055]"
          style={{
            backgroundImage:
              "radial-gradient(circle at 1px 1px, currentColor 1px, transparent 0)",
            backgroundSize: "18px 18px",
          }}
        />
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <span
                aria-hidden
                className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-foreground/10 bg-background/80 shadow-xs backdrop-blur-sm dark:border-white/12 dark:bg-white/[0.04]"
              >
                <Trophy className="size-4 text-foreground/85" />
              </span>
              <h1 className="font-mono text-lg font-bold tracking-tight text-foreground">
                {competition.name}
              </h1>
              {competition.flag_prefix && (
                <span className="rounded-md border border-border/70 bg-background/65 px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground dark:bg-white/[0.03]">
                  {competition.flag_prefix}
                </span>
              )}
              {competition.archived_at && (
                <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/80 px-2 py-0.5 font-mono text-[10px] text-muted-foreground">
                  <Archive className="size-2.5" />
                  {t("ch.hub.archivedBadge")}
                </span>
              )}
            </div>
            {competition.notes && (
              <p className="max-w-2xl text-xs leading-relaxed text-muted-foreground">
                {competition.notes}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-3 pt-0.5">
              <p className="font-mono text-xs text-muted-foreground">
                {total > 0
                  ? t("ch.subtitle.has", { solved, total })
                  : t("ch.subtitle.empty")}
              </p>
              {total > 0 && (
                <div className="flex items-center gap-2">
                  <div className="h-1.5 w-28 overflow-hidden rounded-full bg-border/60 dark:bg-white/[0.08]">
                    <div
                      className={`h-full rounded-full transition-all duration-500 ${
                        solved === total
                          ? "bg-success"
                          : "bg-foreground/75 dark:bg-zinc-200"
                      }`}
                      style={{ width: `${Math.round((solved / total) * 100)}%` }}
                    />
                  </div>
                  <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                    {Math.round((solved / total) * 100)}%
                  </span>
                </div>
              )}
            </div>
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
                    containerState={compContainers?.by_challenge[challenge.id]}
                    onChanged={() => {
                      void mutateChallenges();
                      setTimeout(() => void mutateCompContainers(), 1200);
                    }}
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
