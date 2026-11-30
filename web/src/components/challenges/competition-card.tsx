"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import useSWR from "swr";
import {
  Archive,
  ArchiveRestore,
  ArrowUpRight,
  CheckCircle2,
  Container,
  FileDown,
  FolderDown,
  Loader2,
  Pencil,
  Plug,
  Target,
  Trash2,
  Trophy,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ConfirmDialog } from "@/components/confirm-dialog";
import {
  deleteCompetition,
  deleteCompetitionContainers,
  fetchCompetitionContainers,
  updateCompetition,
  type CompetitionSummary,
  type WriteupGenerationMode,
} from "@/lib/zorvyn";
import { downloadFromApi } from "@/lib/download";
import { useLang } from "@/lib/i18n";
import { CompetitionDialog } from "@/components/challenges/competition-dialog";
import { PlatformDialog } from "@/components/challenges/platform-dialog";

interface CompetitionCardProps {
  competition: CompetitionSummary;
  onChanged: () => void;
}

/** 赛事选择页卡片：黑宝石（暗色）/ 白玉瓷（亮色）切面质感 + 完整赛事名称 + 底部操作栏。 */
export function CompetitionCard({ competition, onChanged }: CompetitionCardProps) {
  const { t } = useLang();
  const router = useRouter();
  const [platformOpen, setPlatformOpen] = React.useState(false);
  const [editOpen, setEditOpen] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const [cleanOpen, setCleanOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState<"wp" | "archive" | null>(null);
  const [exportMode, setExportMode] = React.useState<WriteupGenerationMode>("both");
  const [cleaningContainers, setCleaningContainers] = React.useState(false);
  const [togglingArchive, setTogglingArchive] = React.useState(false);

  const isArchived = Boolean(competition.archived_at);

  const { data: containerInfo, mutate: mutateContainers } = useSWR(
    ["comp-containers", competition.id],
    () => fetchCompetitionContainers(competition.id),
    { refreshInterval: isArchived ? 0 : 15000, revalidateOnFocus: false },
  );

  const existingCount = containerInfo?.existing_count ?? 0;
  const containerTooltip = React.useMemo(() => {
    if (!containerInfo) return "正在检测本赛事容器状态...";
    if (containerInfo.existing_count === 0) {
      return `本赛事所有容器已清空（共 ${containerInfo.total_challenges} 题，已删除 ${containerInfo.deleted_count} 题）`;
    }
    const header = `存在 ${containerInfo.existing_count} 个容器（运行中 ${containerInfo.running_count} / 已停止 ${containerInfo.stopped_count}），已清理 ${containerInfo.deleted_count} 题`;
    const activeList = containerInfo.items
      .filter((it) => it.state !== "missing")
      .slice(0, 6)
      .map((it) => `• ${it.title} [${it.state}]`)
      .join("\n");
    const more = containerInfo.existing_count > 6 ? `\n... 另有 ${containerInfo.existing_count - 6} 个` : "";
    return `${header}\n${activeList}${more}\n\n点击手动删除本赛事全部容器`;
  }, [containerInfo]);

  function handleCleanCompetitionContainers(event: React.MouseEvent) {
    event.stopPropagation();
    if (existingCount === 0 || cleaningContainers) return;
    setCleanOpen(true);
  }

  async function confirmCleanCompetitionContainers() {
    if (existingCount === 0 || cleaningContainers) return;
    setCleaningContainers(true);
    try {
      const res = await deleteCompetitionContainers(competition.id);
      toast.success(`已清理 ${res.removed}/${res.total} 个容器`);
      await mutateContainers();
    } catch (error) {
      toast.error("清理容器失败", {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setCleaningContainers(false);
    }
  }

  async function handleToggleArchive(event: React.MouseEvent) {
    event.stopPropagation();
    if (togglingArchive) return;
    setTogglingArchive(true);
    try {
      await updateCompetition(competition.id, { archived: !isArchived });
      toast.success(
        isArchived
          ? t("ch.hub.toast.unarchived", { name: competition.name })
          : t("ch.hub.toast.archived", { name: competition.name }),
      );
      onChanged();
    } catch (error) {
      toast.error(t("ch.hub.toast.archiveFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setTogglingArchive(false);
    }
  }

  const percent =
    competition.challenge_count > 0
      ? Math.round((competition.solved_count / competition.challenge_count) * 100)
      : 0;
  const isAllSolved = competition.challenge_count > 0 && percent === 100;

  /** 把赛事里已收录的题目 WP 打包成一个 Word 文档下载。 */
  async function exportWriteups(event: React.MouseEvent) {
    event.stopPropagation();
    if (exporting) return;
    setExporting("wp");
    try {
      await downloadFromApi(
        `/api/zorvyn/competitions/${competition.id}/writeup.docx?mode=${exportMode}`,
        `${competition.name}-WP合集-${exportMode}.docx`,
      );
      toast.success(t("ch.hub.exportWpDone"));
    } catch (error) {
      toast.error(t("ch.hub.exportWpFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setExporting(null);
    }
  }

  /** 赛后复盘包：ZIP 里按 赛事/题目/{题目,WP} 分文件夹，附件原样进包。 */
  async function exportArchive(event: React.MouseEvent) {
    event.stopPropagation();
    if (exporting) return;
    setExporting("archive");
    try {
      await downloadFromApi(
        `/api/zorvyn/competitions/${competition.id}/export-archive.zip?mode=${exportMode}`,
        `${competition.name}-复盘包-${exportMode}.zip`,
      );
      toast.success(t("ch.hub.exportArchiveDone"));
    } catch (error) {
      toast.error(t("ch.hub.exportArchiveFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setExporting(null);
    }
  }

  async function confirmDeleteCompetition() {
    try {
      await deleteCompetition(competition.id);
      toast.success(t("ch.toast.competitionDeleted", { name: competition.name }));
      onChanged();
    } catch (error) {
      toast.error(t("ch.toast.deleteFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    }
  }

  return (
    <Card
      role="link"
      tabIndex={0}
      title={t("ch.hub.open")}
      className={`gem-card group relative flex cursor-pointer flex-col overflow-hidden rounded-xl p-0 outline-none hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:ring-ring ${
        isArchived ? "opacity-75 hover:opacity-100" : ""
      }`}
      onClick={() => router.push(`/challenges?comp=${competition.id}`)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          router.push(`/challenges?comp=${competition.id}`);
        }
      }}
    >
      {/* 封面区域：黑宝石 / 白玉切面光泽 + 完整赛事名称 */}
      <div className="gem-cover overflow-hidden border-b border-border/60 px-5 pt-4 pb-4">
        {/* 宝石切面斜向折射高光 */}
        <div
          aria-hidden
          className="gem-facet-sheen pointer-events-none absolute inset-0 opacity-75 transition-opacity duration-300 group-hover:opacity-100"
        />
        {/* 极细棱线点阵底纹 */}
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 opacity-[0.045] dark:opacity-[0.06]"
          style={{
            backgroundImage:
              "radial-gradient(circle at 1px 1px, currentColor 1px, transparent 0)",
            backgroundSize: "18px 18px",
          }}
        />

        {/* 封面顶栏：仅保留奖杯徽章（可选 flag_prefix / 已归档标签）与右上角状态/箭头 */}
        <div className="relative flex items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <span
              aria-hidden
              className="flex size-8 shrink-0 items-center justify-center rounded-lg border border-foreground/10 bg-background/80 shadow-xs backdrop-blur-sm dark:border-white/12 dark:bg-white/[0.04]"
            >
              <Trophy className="size-4 text-foreground/85" />
            </span>
            {competition.flag_prefix && (
              <span className="max-w-[140px] truncate rounded-md border border-border/70 bg-background/65 px-2 py-0.5 font-mono text-[10.5px] text-muted-foreground backdrop-blur-sm dark:bg-white/[0.03]">
                {competition.flag_prefix}
              </span>
            )}
            {isArchived && (
              <span className="inline-flex items-center gap-1 rounded-md border border-border bg-muted/80 px-2 py-0.5 font-mono text-[10px] text-muted-foreground">
                <Archive className="size-2.5" />
                {t("ch.hub.archivedBadge")}
              </span>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {isAllSolved && (
              <CheckCircle2 className="size-4 text-success" aria-label="100% solved" />
            )}
            <ArrowUpRight className="size-4 text-muted-foreground/50 transition-all duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-foreground" />
          </div>
        </div>

        {/* 完整赛事名称：占满整行宽度，最多两行清晰展示 */}
        <h2
          title={competition.name}
          className="relative mt-3.5 line-clamp-2 min-h-[2.75rem] font-mono text-[15px] font-semibold leading-snug tracking-tight text-foreground"
        >
          {competition.name}
        </h2>
      </div>

      {/* 主体内容区：备注 + 导出模式 + 解题进度 */}
      <div className="flex flex-1 flex-col gap-3.5 px-5 pt-4 pb-3.5">
        {competition.notes && (
          <p className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">
            {competition.notes}
          </p>
        )}

        <div className="flex items-center justify-between gap-2" onClick={(event) => event.stopPropagation()}>
          <span className="font-mono text-[11px] text-muted-foreground">{t("wp.exportMode")}</span>
          <Select value={exportMode} onValueChange={(value) => setExportMode(value as WriteupGenerationMode)}>
            <SelectTrigger size="sm" className="h-7 font-mono text-xs" aria-label={t("wp.exportMode")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(["submit", "rookie", "both"] as const).map((value) => (
                <SelectItem key={value} value={value}>{t(`wp.mode.${value}`)}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="mt-auto space-y-2">
          <div className="flex items-center justify-between font-mono text-[12px]">
            <span className="flex items-center gap-1.5 text-muted-foreground">
              <Target className="size-3" />
              {t("ch.hub.challenges", { n: competition.challenge_count })}
            </span>
            <span className="tabular-nums text-muted-foreground">
              <span className="font-semibold text-success">{competition.solved_count}</span>
              <span className="text-muted-foreground/60">
                {" "}
                / {competition.challenge_count} {t("dash.solvedOf")}
              </span>
            </span>
          </div>
          <div className="flex items-center gap-2">
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-border/60 dark:bg-white/[0.08]">
              <div
                className={`h-full rounded-full transition-all duration-500 ${
                  isAllSolved
                    ? "bg-success"
                    : "bg-foreground/75 dark:bg-zinc-200"
                }`}
                style={{ width: `${percent}%` }}
              />
            </div>
            <span className="w-9 shrink-0 text-right font-mono text-[10.5px] tabular-nums text-muted-foreground/80">
              {percent}%
            </span>
          </div>
        </div>
      </div>

      {/* 底部独立操作栏：清晰分组，适配亮暗主题 */}
      <div
        className="flex items-center justify-between gap-1 border-t border-border/60 bg-muted/35 px-3.5 py-2 dark:bg-white/[0.02]"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center gap-0.5">
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-foreground"
            title={t("ch.hub.exportWp")}
            aria-label={t("ch.hub.exportWp")}
            disabled={competition.solved_count === 0 || exporting !== null}
            onClick={exportWriteups}
          >
            {exporting === "wp" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <FileDown className="size-3.5" />
            )}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-foreground"
            title={t("ch.hub.exportArchive")}
            aria-label={t("ch.hub.exportArchive")}
            disabled={competition.solved_count === 0 || exporting !== null}
            onClick={exportArchive}
          >
            {exporting === "archive" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <FolderDown className="size-3.5" />
            )}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className={
              existingCount > 0
                ? "relative size-8 border border-amber-500/60 bg-amber-500/15 text-amber-600 dark:text-amber-400 hover:border-destructive/60 hover:bg-destructive/15 hover:text-destructive"
                : "size-8 text-muted-foreground/35 opacity-50"
            }
            title={containerTooltip}
            aria-label="清理本赛事容器"
            disabled={existingCount === 0 || cleaningContainers}
            onClick={(e) => void handleCleanCompetitionContainers(e)}
          >
            {cleaningContainers ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Container className="size-3.5" />
            )}
            {existingCount > 0 && (
              <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 font-mono text-[9px] font-bold text-black">
                {existingCount}
              </span>
            )}
          </Button>
        </div>

        <div className="flex items-center gap-0.5">
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-foreground"
            title={t("cmp.editTitle")}
            aria-label={t("cmp.editTitle")}
            onClick={(event) => {
              event.stopPropagation();
              setEditOpen(true);
            }}
          >
            <Pencil className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-foreground"
            title={t("ch.platform.title")}
            aria-label={t("ch.platform.title")}
            onClick={(event) => {
              event.stopPropagation();
              setPlatformOpen(true);
            }}
          >
            <Plug className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className={
              isArchived
                ? "size-8 text-amber-600 dark:text-amber-400 hover:text-foreground"
                : "size-8 text-muted-foreground hover:text-foreground"
            }
            title={isArchived ? t("ch.hub.unarchive") : t("ch.hub.archive")}
            aria-label={isArchived ? t("ch.hub.unarchive") : t("ch.hub.archive")}
            disabled={togglingArchive}
            onClick={(e) => void handleToggleArchive(e)}
          >
            {togglingArchive ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : isArchived ? (
              <ArchiveRestore className="size-3.5" />
            ) : (
              <Archive className="size-3.5" />
            )}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-destructive"
            title={t("ch.deleteCompetition")}
            aria-label={t("ch.deleteCompetition")}
            onClick={(event) => {
              event.stopPropagation();
              setDeleteOpen(true);
            }}
          >
            <Trash2 className="size-3.5" />
          </Button>
        </div>
      </div>

      <CompetitionDialog
        open={editOpen}
        onOpenChange={setEditOpen}
        competition={competition}
        onSaved={onChanged}
      />
      <PlatformDialog
        competitionId={competition.id}
        open={platformOpen}
        onOpenChange={setPlatformOpen}
      />
      <div onClick={(event) => event.stopPropagation()}>
        <ConfirmDialog
          open={cleanOpen}
          onOpenChange={setCleanOpen}
          title="清理本赛事容器"
          description={`确认手动删除赛事「${competition.name}」下的全部 ${existingCount} 个容器？删除后容器内未导出的工作区文件将被清空。`}
          confirmLabel="确认清理"
          destructive
          onConfirm={confirmCleanCompetitionContainers}
        />
        <ConfirmDialog
          open={deleteOpen}
          onOpenChange={setDeleteOpen}
          title={t("ch.deleteCompetition")}
          description={t("ch.toast.confirmDeleteCompetition", { name: competition.name })}
          confirmLabel={t("c.delete")}
          destructive
          onConfirm={confirmDeleteCompetition}
        />
      </div>
    </Card>
  );
}
