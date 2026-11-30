"use client";

import * as React from "react";
import { createPortal } from "react-dom";
import { toast } from "sonner";
import {
  Bell,
  Check,
  Copy,
  CornerDownLeft,
  Flag,
  History,
  Loader2,
  ScanSearch,
  Send,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { clockOf } from "@/lib/events";
import {
  createChallengeFlag,
  submitFlagToPlatform,
  type ChallengeFlag,
  type FlagCandidate,
  type FlagResult,
  type PlatformConfigView,
} from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

interface FlagSubmitCardProps {
  challengeId: string;
  flags: ChallengeFlag[] | undefined;
  candidates: FlagCandidate[] | undefined;
  platformBound: PlatformConfigView | undefined;
  onChanged: () => void;
}

/**
 * 独立 Flag 提交与候选卡片：将高频输入的 flagInput 状态与历史浮层完全隔离，
 * 敲字不再触发题目详情页与 AttackGraph 重渲染。
 */
export const FlagSubmitCard = React.memo(function FlagSubmitCard({
  challengeId,
  flags,
  candidates,
  platformBound,
  onChanged,
}: FlagSubmitCardProps) {
  const { t } = useLang();
  const [flagInput, setFlagInput] = React.useState("");
  const [flagBusy, setFlagBusy] = React.useState<FlagResult | null>(null);
  const [platformBusy, setPlatformBusy] = React.useState(false);
  const [notifyState, setNotifyState] = React.useState<string>(() =>
    typeof Notification === "undefined" ? "denied" : Notification.permission,
  );
  const [flagHistOpen, setFlagHistOpen] = React.useState(false);
  const [flagHistPos, setFlagHistPos] = React.useState<{ top: number; right: number } | null>(null);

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
      onChanged();
    } catch (err) {
      toast.error(t("cd.flag.recordFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setFlagBusy(null);
    }
  }

  async function submitToPlatform(overrideFlag?: string) {
    setPlatformBusy(true);
    try {
      const targetFlag = (overrideFlag ?? flagInput).trim() || undefined;
      const result = await submitFlagToPlatform(challengeId, targetFlag);
      if (result.ok || result.synced_result === "correct") {
        toast.success(t("ch.platform.submitOk"), {
          description:
            result.synced_result === "correct"
              ? result.detail || t("ch.platform.syncedCorrect")
              : result.detail || undefined,
        });
        setFlagInput("");
        onChanged();
      } else if (result.synced_result === "wrong") {
        toast.warning(t("ch.platform.submitWrong"), {
          description: result.detail
            ? `${result.detail} · ${t("ch.platform.syncedWrong")}`
            : t("ch.platform.syncedWrong"),
        });
        setFlagInput("");
        onChanged();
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
    setNotifyState(permission);
    if (permission === "granted") {
      toast.success(t("ch.notify.desktopOn"));
    } else {
      toast.warning(t("ch.notify.desktopBlocked"));
    }
  }

  return (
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
              disabled={platformBusy || flagBusy !== null}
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
            onClick={() => void enableDesktopNotifications()}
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

      {flagHistOpen && flags && flags.length > 0 && flagHistPos && createPortal(
        <>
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
              <div
                key={candidate.flag}
                className="flex w-full items-center gap-2 rounded-md border border-primary/25 bg-background/60 px-2.5 py-1.5 transition-colors hover:border-primary/60 hover:bg-primary/5"
              >
                <button
                  type="button"
                  title={t("cd.candidates.title")}
                  onClick={() => {
                    setFlagInput(candidate.flag);
                    toast.info(t("cd.candidates.filled"), {
                      description: t("cd.candidates.filledHint"),
                    });
                  }}
                  className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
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
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="h-6 px-1.5 font-mono text-[10px] text-muted-foreground hover:text-foreground"
                  title={t("cd.candidates.copy")}
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(candidate.flag);
                      toast.success(t("ch.card.flagCopied"), { description: candidate.flag });
                    } catch {
                      toast.error(t("ch.toast.actionFailed"));
                    }
                  }}
                >
                  <Copy className="size-3" />
                </Button>
                {platformBound && platformBound.platform !== "none" && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={platformBusy || flagBusy !== null}
                    className="h-6 border-primary/40 bg-primary/10 px-2 font-mono text-[10px] text-primary hover:bg-primary/20"
                    onClick={() => void submitToPlatform(candidate.flag)}
                  >
                    {platformBusy ? (
                      <Loader2 className="size-2.5 animate-spin" />
                    ) : (
                      <Send className="size-2.5" />
                    )}
                    {t("cd.candidates.quickSubmit")}
                  </Button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </Card>
  );
});
