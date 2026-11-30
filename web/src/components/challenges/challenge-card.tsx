"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import {
  ArrowUpRight,
  Container,
  Copy,
  Loader2,
  Paperclip,
  Pause,
  Pin,
  PinOff,
  Play,
  RotateCcw,
  Terminal,
  Trash2,
  Trophy,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import {
  deleteChallenge,
  requestContainerCleanup,
  restartChallenge,
  updateChallenge,
  updateChallengeStatus,
  type ChallengeSummary,
} from "@/lib/zorvyn";
import { CATEGORY_META, STATUS_META } from "@/lib/categories";
import { useLang } from "@/lib/i18n";

interface ChallengeCardProps {
  challenge: ChallengeSummary;
  onChanged: () => void;
  onOpenLive?: (projectId: string, title: string) => void;
  containerState?: string;
}

export function ChallengeCard({
  challenge,
  onChanged,
  onOpenLive,
  containerState,
}: ChallengeCardProps) {
  const [acting, setActing] = React.useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = React.useState(false);
  const router = useRouter();
  const { t } = useLang();

  const category = CATEGORY_META[challenge.category];
  const status = STATUS_META[challenge.status];
  const CategoryIcon = category.icon;
  const project = challenge.project;
  const pinned = (challenge.priority ?? 0) > 0;
  const canRestart =
    challenge.status === "solved" || project?.status === "completed";

  async function run(action: string, fn: () => Promise<unknown>, done: string) {
    setActing(action);
    try {
      await fn();
      toast.success(done, { description: challenge.title });
      onChanged();
    } catch (error) {
      toast.error(t("ch.toast.actionFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setActing(null);
    }
  }

  const togglePause = () =>
    run(
      "toggle",
      () =>
        updateChallengeStatus(
          challenge.id,
          challenge.status === "paused" ? "active" : "stopped",
        ),
      challenge.status === "paused" ? t("ch.toast.toggled") : t("ch.toast.paused"),
    );

  const togglePin = () =>
    run(
      "pin",
      () => updateChallenge(challenge.id, { priority: pinned ? 0 : 1 }),
      pinned ? t("ch.unpin") : t("ch.pin"),
    );

  const restart = () =>
    run("restart", () => restartChallenge(challenge.id), t("ch.toast.restarted"));

  const cleanupContainer = () =>
    run(
      "container",
      () => requestContainerCleanup(challenge.id),
      t("ch.toast.containerCleaned"),
    );

  const remove = () =>
    run("delete", () => deleteChallenge(challenge.id), t("ch.toast.deleted"));

  async function copyEnvUrl(event: React.MouseEvent) {
    event.stopPropagation();
    try {
      await navigator.clipboard.writeText(challenge.env_url);
      toast.success(t("ch.card.envCopied"), { description: challenge.env_url });
    } catch {
      toast.error(t("ch.toast.actionFailed"));
    }
  }

  async function copyFlag(event: React.MouseEvent) {
    event.stopPropagation();
    if (!challenge.flag) return;
    try {
      await navigator.clipboard.writeText(challenge.flag);
      toast.success(t("ch.card.flagCopied"), { description: challenge.flag });
    } catch {
      toast.error(t("ch.toast.actionFailed"));
    }
  }

  return (
    <Card
      role="link"
      tabIndex={0}
      className={cn(
        "gem-card group relative flex cursor-pointer flex-col gap-3 overflow-hidden rounded-xl p-5 outline-none hover:-translate-y-0.5 focus-visible:ring-2 focus-visible:ring-ring",
        pinned && "ring-1 ring-foreground/20 dark:ring-white/20",
      )}
      onClick={() => router.push(`/challenges/${challenge.id}`)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          router.push(`/challenges/${challenge.id}`);
        }
      }}
    >
      <div
        aria-hidden
        className="gem-facet-sheen pointer-events-none absolute inset-x-0 top-0 h-20 opacity-45 transition-opacity duration-300 group-hover:opacity-80"
      />
      {/* 头部：分类铭牌 + 附件数 | 分值 + 状态 + 悬停箭头 */}
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span
            aria-hidden
            className={cn(
              "flex size-7 shrink-0 items-center justify-center rounded-md border",
              category.badge,
            )}
          >
            <CategoryIcon className="size-3.5" />
          </span>
          <span className="truncate font-mono text-[11px] text-muted-foreground">
            {t(`cat.${challenge.category}`)}
          </span>
          {pinned && (
            <span className="flex shrink-0 items-center gap-0.5 rounded-full border border-primary/40 bg-primary/15 px-1.5 py-0.5 font-mono text-[10px] text-primary">
              <Pin className="size-2.5" />
              {t("ch.pinnedBadge")}
            </span>
          )}
          {challenge.attachment_count > 0 && (
            <span
              title={t("ch.card.attachTip", { n: challenge.attachment_count })}
              className="flex shrink-0 items-center gap-0.5 rounded-full border border-border bg-muted/60 px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground"
            >
              <Paperclip className="size-2.5" />
              {challenge.attachment_count}
            </span>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {challenge.points > 0 && (
            <span className="font-mono text-xs tabular-nums text-muted-foreground">
              {t("ch.card.points", { n: challenge.points })}
            </span>
          )}
          <Badge
            variant="outline"
            className={cn(
              "gap-1.5 font-mono text-[11px]",
              status.badge,
              challenge.status === "running" && "animate-pulse-glow",
            )}
          >
            <span className="size-1.5 rounded-full bg-current" />
            {t(`status.${challenge.status}`)}
          </Badge>
          <ArrowUpRight className="size-3.5 shrink-0 text-muted-foreground/50 opacity-0 transition-opacity group-hover:opacity-100" />
        </div>
      </div>

      <Link
        href={`/challenges/${challenge.id}`}
        onClick={(event) => event.stopPropagation()}
        className="font-mono text-sm font-semibold transition-colors hover:text-primary"
      >
        {challenge.title}
      </Link>

      <p className="line-clamp-2 min-h-[2rem] text-xs leading-relaxed text-muted-foreground">
        {challenge.description || t("ch.noDesc")}
      </p>

      {challenge.status === "solved" && challenge.flag && (
        <button
          type="button"
          title={t("ch.card.copyFlag")}
          onClick={copyFlag}
          className="flex items-center gap-1.5 rounded-md border border-success/30 bg-success/10 px-2.5 py-1.5 text-left transition-colors hover:border-success/50"
        >
          <Trophy className="size-3 shrink-0 text-success" />
          <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-success">
            {challenge.flag}
          </span>
          <Copy className="size-3 shrink-0 text-success/60" />
        </button>
      )}

      {/* 底部数据区：难度刻度 + 图谱统计 / 靶机地址 / 操作 */}
      <div className="mt-auto space-y-2.5 border-t border-border/60 pt-3 text-[12px] leading-relaxed text-muted-foreground">
        <div className="flex items-center justify-between gap-3">
          <span
            className="flex shrink-0 items-center gap-1.5"
            title={t("ch.difficulty", { n: challenge.difficulty })}
          >
            <span className="font-mono text-[10px] uppercase tracking-[0.08em] text-muted-foreground/60">
              {t("ch.card.diffLabel")}
            </span>
            <span className="flex items-end gap-[2.5px]">
              {Array.from({ length: 10 }, (_, i) => (
                <span
                  key={i}
                  className={cn(
                    "h-3 w-[3px] rounded-[1px]",
                    i < challenge.difficulty ? category.bar : "bg-border/50",
                  )}
                />
              ))}
            </span>
          </span>
          {project ? (
            <span className="flex min-w-0 items-center gap-2">
              <span className="truncate">
                {t("ch.card.graphStats", {
                  f: project.fact_count,
                  i: project.intent_count,
                  h: project.hint_count,
                })}
              </span>
              {project.working_intent_count > 0 && (
                <span className="flex shrink-0 items-center gap-1 text-primary">
                  <Loader2 className="size-3 animate-spin" />
                  {project.working_intent_count} {t("ch.executing")}
                </span>
              )}
            </span>
          ) : (
            <span className="shrink-0">{t("ch.noProject")}</span>
          )}
        </div>
        {challenge.env_url && (
          <button
            type="button"
            title={t("ch.card.copyEnv")}
            onClick={copyEnvUrl}
            className="flex w-full min-w-0 items-center gap-1.5 text-left font-mono text-[12px] text-primary/70 transition-colors hover:text-primary"
          >
            <span className="min-w-0 flex-1 truncate">{challenge.env_url}</span>
            <Copy className="size-3 shrink-0" />
          </button>
        )}
        <div className="flex items-center justify-end gap-1.5">
        {challenge.project_id && onOpenLive && (
          <Button
            variant="ghost"
            size="icon"
            className="size-8"
            title={t("ch.liveBtn")}
            aria-label={t("ch.liveBtn")}
            onClick={(event) => {
              event.stopPropagation();
              onOpenLive(challenge.project_id!, challenge.title);
            }}
          >
            <Terminal className="size-3.5" />
          </Button>
        )}
        {challenge.status !== "solved" && (
          <Button
            variant="ghost"
            size="icon"
            className={cn("size-8", pinned && "text-primary")}
            title={pinned ? t("ch.unpin") : t("ch.pin")}
            aria-label={pinned ? t("ch.unpin") : t("ch.pin")}
            disabled={acting !== null}
            onClick={(event) => {
              event.stopPropagation();
              togglePin();
            }}
          >
            {acting === "pin" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : pinned ? (
              <PinOff className="size-3.5" />
            ) : (
              <Pin className="size-3.5" />
            )}
          </Button>
        )}
        {challenge.status !== "solved" && (
          <Button
            variant="ghost"
            size="icon"
            className="size-8"
            title={challenge.status === "paused" ? t("ch.card.resume") : t("ch.card.pause")}
            aria-label={challenge.status === "paused" ? t("ch.card.resume") : t("ch.card.pause")}
            disabled={acting !== null}
            onClick={(event) => {
              event.stopPropagation();
              togglePause();
            }}
          >
            {acting === "toggle" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : challenge.status === "paused" ? (
              <Play className="size-3.5" />
            ) : (
              <Pause className="size-3.5" />
            )}
          </Button>
        )}
        {canRestart && (
          <Button
            variant="ghost"
            size="icon"
            className="size-8"
            title={t("ch.card.restart")}
            aria-label={t("ch.card.restart")}
            disabled={acting !== null}
            onClick={(event) => {
              event.stopPropagation();
              restart();
            }}
          >
            {acting === "restart" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <RotateCcw className="size-3.5" />
            )}
          </Button>
        )}
        {project && challenge.status !== "running" && (
          <Button
            variant="ghost"
            size="icon"
            className={
              containerState && containerState !== "missing"
                ? "size-8 border border-amber-500/60 bg-amber-500/15 text-amber-400 shadow-[0_0_10px_rgba(245,158,11,0.4)] hover:border-destructive/60 hover:bg-destructive/15 hover:text-destructive"
                : "size-8 text-muted-foreground/35 opacity-50"
            }
            title={
              containerState
                ? containerState !== "missing"
                  ? `容器存在（${containerState}），点击手动删除`
                  : "容器已删除 / 不存在"
                : t("ch.card.container")
            }
            aria-label={t("ch.card.container")}
            disabled={acting !== null || containerState === "missing"}
            onClick={(event) => {
              event.stopPropagation();
              cleanupContainer();
            }}
          >
            {acting === "container" ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Container className="size-3.5" />
            )}
          </Button>
        )}
        <Button
          variant="ghost"
          size="icon"
          className="size-8 text-muted-foreground hover:text-destructive"
          title={t("ch.card.delete")}
          aria-label={t("c.delete")}
          disabled={acting !== null}
          onClick={(event) => {
            event.stopPropagation();
            setConfirmOpen(true);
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

      {/* 删除是级联破坏（项目/攻击图/flag/WP 全没了），用真弹窗确认代替一闪而过的 toast。 */}
      <Dialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <DialogContent onClick={(event) => event.stopPropagation()} className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="font-mono text-sm">{t("ch.card.deleteTitle")}</DialogTitle>
            <DialogDescription>
              {t("ch.card.deleteDesc", { title: challenge.title })}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setConfirmOpen(false)}>
              {t("c.cancel")}
            </Button>
            <Button
              variant="destructive"
              size="sm"
              disabled={acting !== null}
              onClick={(event) => {
                event.stopPropagation();
                setConfirmOpen(false);
                remove();
              }}
            >
              {acting === "delete" ? <Loader2 className="size-3.5 animate-spin" /> : t("c.delete")}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
