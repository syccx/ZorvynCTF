"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { ArrowUpRight, FileDown, FolderDown, Plug, Target, Trash2, Trophy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { deleteCompetition, type CompetitionSummary } from "@/lib/cairn";
import { useLang } from "@/lib/i18n";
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
  const percent =
    competition.challenge_count > 0
      ? Math.round((competition.solved_count / competition.challenge_count) * 100)
      : 0;

  /** 把赛事里已收录的题目 WP 打包成一个 Word 文档下载。 */
  async function exportWriteups(event: React.MouseEvent) {
    event.stopPropagation();
    try {
      const response = await fetch(
        `/api/cairn/competitions/${competition.id}/writeup.docx`,
      );
      if (!response.ok) {
        let detail = `HTTP ${response.status}`;
        try {
          const body = await response.json();
          if (body && typeof body === "object" && "detail" in body) {
            detail = String(body.detail);
          }
        } catch {
          // 非 JSON 错误体，保留 HTTP 状态码
        }
        toast.error(t("ch.hub.exportWpFailed"), { description: detail });
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${competition.name}-WP合集.docx`;
      anchor.click();
      URL.revokeObjectURL(url);
      toast.success(t("ch.hub.exportWpDone"));
    } catch (error) {
      toast.error(t("ch.hub.exportWpFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    }
  }

  /** 赛后复盘包：ZIP 里按 赛事/题目/{题目,WP} 分文件夹，附件原样进包。 */
  async function exportArchive(event: React.MouseEvent) {
    event.stopPropagation();
    try {
      const response = await fetch(
        `/api/cairn/competitions/${competition.id}/export-archive.zip`,
      );
      if (!response.ok) {
        let detail = `HTTP ${response.status}`;
        try {
          const body = await response.json();
          if (body && typeof body === "object" && "detail" in body) {
            detail = String(body.detail);
          }
        } catch {
          // 非 JSON 错误体，保留 HTTP 状态码
        }
        toast.error(t("ch.hub.exportArchiveFailed"), { description: detail });
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${competition.name}-复盘包.zip`;
      anchor.click();
      URL.revokeObjectURL(url);
      toast.success(t("ch.hub.exportArchiveDone"));
    } catch (error) {
      toast.error(t("ch.hub.exportArchiveFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    }
  }

  async function handleDelete(event: React.MouseEvent) {
    event.stopPropagation();
    toast(t("ch.toast.confirmDeleteCompetition", { name: competition.name }), {
      action: {
        label: t("c.delete"),
        onClick: async () => {
          try {
            await deleteCompetition(competition.id);
            toast.success(
              t("ch.toast.competitionDeleted", { name: competition.name }),
            );
            onChanged();
          } catch (error) {
            toast.error(t("ch.toast.deleteFailed"), {
              description:
                error instanceof Error ? error.message : String(error),
            });
          }
        },
      },
    });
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
            disabled={competition.solved_count === 0}
            onClick={exportWriteups}
          >
            <FileDown className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground hover:text-primary"
            title={t("ch.hub.exportArchive")}
            aria-label={t("ch.hub.exportArchive")}
            disabled={competition.solved_count === 0}
            onClick={exportArchive}
          >
            <FolderDown className="size-3.5" />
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
            onClick={handleDelete}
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
      <PlatformDialog
        competitionId={competition.id}
        open={platformOpen}
        onOpenChange={setPlatformOpen}
      />
    </Card>
  );
}
