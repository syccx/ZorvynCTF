"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { ArrowUpRight, FileDown, FolderDown, Loader2, Pencil, Plug, Target, Trash2, Trophy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { deleteCompetition, type CompetitionSummary, type WriteupGenerationMode } from "@/lib/cairn";
import { downloadFromApi } from "@/lib/download";
import { useLang } from "@/lib/i18n";
import { CompetitionDialog } from "@/components/challenges/competition-dialog";
import { PlatformDialog } from "@/components/challenges/platform-dialog";

interface CompetitionCardProps {
  competition: CompetitionSummary;
  onChanged: () => void;
}

/** 赛事选择页的卡片：整卡可点进入对应题目墙。 */
export function CompetitionCard({ competition, onChanged }: CompetitionCardProps) {
  const { t } = useLang();
  const router = useRouter();
  const [platformOpen, setPlatformOpen] = React.useState(false);
  const [editOpen, setEditOpen] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const [exporting, setExporting] = React.useState<"wp" | "archive" | null>(null);
  const [exportMode, setExportMode] = React.useState<WriteupGenerationMode>("both");
  const percent =
    competition.challenge_count > 0
      ? Math.round((competition.solved_count / competition.challenge_count) * 100)
      : 0;

  /** 把赛事里已收录的题目 WP 打包成一个 Word 文档下载。 */
  async function exportWriteups(event: React.MouseEvent) {
    event.stopPropagation();
    if (exporting) return;
    setExporting("wp");
    try {
      await downloadFromApi(
        `/api/cairn/competitions/${competition.id}/writeup.docx?mode=${exportMode}`,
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
        `/api/cairn/competitions/${competition.id}/export-archive.zip?mode=${exportMode}`,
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
      title={t("ch.hub.open")}
      className="glass-card group relative flex cursor-pointer flex-col gap-4 overflow-hidden rounded-xl p-5 transition-all duration-300 hover:-translate-y-0.5 hover:border-primary/35"
      onClick={() => router.push(`/challenges?comp=${competition.id}`)}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <span
            aria-hidden
            className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-primary/30 bg-primary/10"
          >
            <Trophy className="size-4 text-primary" />
          </span>
          <div className="min-w-0">
            <p className="truncate font-mono text-sm font-semibold transition-colors group-hover:text-primary">
              {competition.name}
            </p>
            <p className="mt-0.5 truncate font-mono text-[10.5px] text-muted-foreground/60">
              {competition.id}
              {competition.flag_prefix ? ` · ${competition.flag_prefix}` : ""}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-0.5">
          <ArrowUpRight className="size-3.5 text-muted-foreground/50 opacity-0 transition-opacity group-hover:opacity-100" />
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-primary"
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
            className="size-8 text-muted-foreground hover:text-primary"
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
            className="size-8 text-muted-foreground hover:text-primary"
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
            className="size-8 text-muted-foreground hover:text-primary"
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

      {competition.notes && (
        <p className="line-clamp-2 text-xs leading-relaxed text-muted-foreground">
          {competition.notes}
        </p>
      )}

      <div className="flex items-center justify-between gap-2" onClick={(event) => event.stopPropagation()}>
        <span className="font-mono text-[11px] text-muted-foreground">{t("wp.exportMode")}</span>
        <Select value={exportMode} onValueChange={(value) => setExportMode(value as WriteupGenerationMode)}>
          <SelectTrigger size="sm" className="font-mono text-xs" aria-label={t("wp.exportMode")}>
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
            <span className="text-success">{competition.solved_count}</span>
            <span className="text-muted-foreground/60">
              {" "}
              / {competition.challenge_count} {t("dash.solvedOf")}
            </span>
          </span>
        </div>
        <div className="flex items-center gap-2">
          <div className="h-1 flex-1 overflow-hidden rounded-full bg-border/40">
            <div
              className="h-full rounded-full bg-primary transition-all"
              style={{ width: `${percent}%` }}
            />
          </div>
          <span className="w-9 shrink-0 text-right font-mono text-[10.5px] tabular-nums text-muted-foreground/70">
            {percent}%
          </span>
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
