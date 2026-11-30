"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import {
  BookPlus,
  Copy,
  Download,
  FileText,
  Loader2,
  Pencil,
  RefreshCw,
  Save,
  Sparkles,
  X,
} from "lucide-react";
import type { Components } from "react-markdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { BASE_MD_COMPONENTS, MarkdownView } from "@/components/markdown-view";
import { cn } from "@/lib/utils";
import { clockOf } from "@/lib/events";
import {
  distillChallengeCard,
  fetchWriteup,
  fetchWriteupStatus,
  generateWriteup,
  updateWriteup,
  type WriteupMode,
  type WriteupGenerationMode,
} from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";
import { writeupAssetUrl } from "@/lib/writeup-assets";

function formatElapsed(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return m > 0 ? `${m}m${String(s).padStart(2, "0")}s` : `${s}s`;
}

interface WriteupPanelProps {
  challengeId: string;
  solved: boolean;
}

export function WriteupPanel({ challengeId, solved }: WriteupPanelProps) {
  return <WriteupPanelContent key={challengeId} challengeId={challengeId} solved={solved} />;
}

function WriteupPanelContent({ challengeId, solved }: WriteupPanelProps) {
  const { t } = useLang();
  const [mode, setMode] = React.useState<WriteupMode>("submit");
  const [generationMode, setGenerationMode] = React.useState<WriteupGenerationMode>("submit");
  const [requesting, setRequesting] = React.useState(false);
  const [elapsed, setElapsed] = React.useState(0);
  const [editing, setEditing] = React.useState(false);
  const [editDraft, setEditDraft] = React.useState("");
  const [savingEdit, setSavingEdit] = React.useState(false);
  const [distilling, setDistilling] = React.useState(false);
  const { data: status, mutate: mutateStatus } = useSWR(
    ["writeup-status", challengeId],
    () => fetchWriteupStatus(challengeId),
    {
      // 仅在生成中 3s 轮询，空闲时停止空转轮询；页面切换回来时自动 revalidate。
      refreshInterval: (latest) => (latest?.status === "generating" ? 3000 : 0),
    },
  );
  const pending = requesting || status?.status === "generating";
  const { data, error, isLoading, mutate } = useSWR(
    ["writeup", challengeId],
    () => fetchWriteup(challengeId, "submit"),
    { refreshInterval: pending ? 3000 : 0 },
  );
  const variants = data?.variants ?? {};
  const selectedVariant = variants[mode] ?? (data?.mode === mode ? data : undefined);
  const writeup = selectedVariant?.markdown ? selectedVariant : undefined;
  const activeModes = status?.generating_modes ?? [];
  const selectedPending = pending && (activeModes.length === 0 || activeModes.includes(mode));
  const variantError = status?.variants?.[mode]?.status === "error"
    ? status.variants[mode]?.error || t("wp.variantFailed", { mode: t(`wp.mode.${mode}`) })
    : undefined;
  const previousGenerating = React.useRef(false);
  const generatingModes = React.useRef<WriteupMode[]>([]);
  const mounted = React.useRef(true);

  React.useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  // 两版共用后台任务：切换阅读版本不影响任务轮询；完成后刷新缓存中的各版。
  React.useEffect(() => {
    if (!status) return;
    const generating = status.status === "generating";
    if (generating) {
      generatingModes.current = [...new Set([...generatingModes.current, ...status.generating_modes])];
    }
    if (previousGenerating.current && !generating) {
      const completedModes = generatingModes.current;
      generatingModes.current = [];
      void mutate().then((fresh) => {
        if (!mounted.current) return;
        const failed = completedModes.map((value) => status.variants?.[value]).filter((variant) => variant?.status === "error");
        if (failed.length) {
          toast.error(t("wp.genFailed"), { description: failed.map((variant) => variant?.error).filter(Boolean).join("; ") });
        } else {
          toast.success(t("wp.done"), {
            description: fresh?.variants?.[mode]?.generated_by === "fallback" ? t("wp.autoMode") : undefined,
          });
        }
      }).catch(() => {});
    }
    previousGenerating.current = generating;
  }, [status, mutate, mode, t]);

  React.useEffect(() => {
    if (!pending) return;
    const tick = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(tick);
  }, [pending]);

  const markdownComponents: Components = React.useMemo(
    () => ({
      ...BASE_MD_COMPONENTS,
      img: ({ src, alt }) => {
        const safeSrc = writeupAssetUrl(typeof src === "string" ? src : undefined, challengeId);
        if (!safeSrc) {
          return <span className="my-2 inline-block text-xs text-muted-foreground">{t("wp.imageBlocked", { alt: alt || t("wp.imageAlt") })}</span>;
        }
        // Screenshot URLs are challenge-scoped local files; preserve their actual
        // dimensions and bytes rather than sending them to an image optimizer.
        // eslint-disable-next-line @next/next/no-img-element
        return <img src={safeSrc} alt={alt || t("wp.imageAlt")} loading="lazy" className="my-3 h-auto max-w-full rounded-md border border-border/60" />;
      },
    }),
    [challengeId, t],
  );

  async function copyMarkdown() {
    if (!writeup?.markdown) return;
    try {
      await navigator.clipboard.writeText(writeup.markdown);
      toast.success(t("wp.copied"));
    } catch {
      toast.error(t("ch.toast.actionFailed"));
    }
  }

  async function saveEditedWriteup() {
    const content = editDraft.trim();
    if (!content) return;
    setSavingEdit(true);
    try {
      await updateWriteup(challengeId, mode, content);
      toast.success(t("wp.saved"));
      setEditing(false);
      await Promise.all([mutate(), mutateStatus()]);
    } catch (err) {
      toast.error(t("wp.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleDistillCard() {
    if (distilling) return;
    setDistilling(true);
    try {
      const res = await distillChallengeCard(challengeId);
      if (res.created > 0) {
        toast.success(t("wp.distillDone", { n: res.created }));
      } else {
        toast.info(t("wp.distillMerged"));
      }
    } catch (err) {
      toast.error(t("wp.distillFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setDistilling(false);
    }
  }

  async function runGenerate() {
    if (pending) return;
    setRequesting(true);
    try {
      const result = await generateWriteup(challengeId, generationMode);
      if (!mounted.current) return;
      if (result.already_running) {
        await mutateStatus();
        toast.info(t("wp.alreadyRunning"));
        return;
      }
      setElapsed(0);
      await mutateStatus({
        status: "generating",
        has_writeup: Boolean(data),
        generating_modes: result.generating_modes ?? (generationMode === "both" ? ["submit", "rookie"] : [generationMode]),
        variants: status?.variants ?? {},
      }, { revalidate: false });
    } catch (err) {
      if (!mounted.current) return;
      toast.error(t("wp.genFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      if (mounted.current) setRequesting(false);
    }
  }

  return (
    <Card className="glass-card rounded-xl p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FileText className="size-4 text-primary" />
          <h2 className="font-mono text-sm font-semibold">{t("wp.title")}</h2>
          {writeup && (
            <Badge
              variant="outline"
              className={cn(
                "font-mono text-[11px]",
                writeup.generated_by === "llm"
                  ? "border-primary/40 bg-primary/10 text-primary"
                  : "border-border bg-muted/40 text-muted-foreground",
              )}
            >
              {writeup.generated_by === "llm" ? writeup.model : t("wp.autoBadge")}
            </Badge>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Select value={generationMode} onValueChange={(value) => setGenerationMode(value as WriteupGenerationMode)} disabled={pending}>
            <SelectTrigger size="sm" className="font-mono text-xs" aria-label={t("wp.generationMode")}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(["submit", "rookie", "both"] as const).map((value) => (
                <SelectItem key={value} value={value}>{t(`wp.mode.${value}`)}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            variant="outline"
            size="sm"
            className="font-mono text-xs"
            disabled={pending}
            onClick={runGenerate}
          >
            {pending ? (
              <>
                <Loader2 className="size-3.5 animate-spin" />
                {t("wp.generating", { t: formatElapsed(elapsed) })}
              </>
            ) : writeup ? (
              <>
                <RefreshCw className="size-3.5" />
                {t("wp.regenerate")}
              </>
            ) : (
              <>
                <Sparkles className="size-3.5" />
                {t("wp.generate")}
              </>
            )}
          </Button>
          {writeup && (
            <Button
              size="sm"
              variant="outline"
              className="font-mono text-xs"
              disabled={distilling || pending}
              onClick={() => void handleDistillCard()}
            >
              {distilling ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <BookPlus className="size-3.5" />
              )}
              {t("wp.distill")}
            </Button>
          )}
          {writeup && (
            <Button
              size="sm"
              variant="outline"
              className="font-mono text-xs"
              onClick={() => void copyMarkdown()}
            >
              <Copy className="size-3.5" />
              {t("wp.copyMd")}
            </Button>
          )}
          {!editing && (
            <Button
              size="sm"
              variant="outline"
              className="font-mono text-xs"
              disabled={pending}
              onClick={() => {
                setEditDraft(writeup?.markdown ?? "");
                setEditing(true);
              }}
            >
              <Pencil className="size-3.5" />
              {t("wp.edit")}
            </Button>
          )}
          {writeup ? <Button
            size="sm"
            className="border-success/40 bg-success/10 font-mono text-xs text-success hover:bg-success/20"
            variant="outline"
            asChild
          >
            <a href={`/api/zorvyn/challenges/${encodeURIComponent(challengeId)}/writeup.docx?mode=${mode}`} download>
              <Download className="size-3.5" />
              {t("wp.download")}
            </a>
          </Button> : <Button size="sm" variant="outline" className="font-mono text-xs" disabled>
            <Download className="size-3.5" />
            {t("wp.download")}
          </Button>}
        </div>
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-2" role="group" aria-label={t("wp.viewMode")}>
        {(["submit", "rookie"] as const).map((value) => (
          <Button
            key={value}
            variant={mode === value ? "secondary" : "ghost"}
            size="sm"
            className="font-mono text-xs"
            aria-pressed={mode === value}
            aria-label={t(`wp.mode.${value}`)}
            onClick={() => {
              setMode(value);
              setGenerationMode(value);
              setEditing(false);
            }}
          >
            {t(`wp.mode.${value}`)}
            {variants[value]?.markdown && <span className="size-1.5 rounded-full bg-success" title={t("wp.available")} />}
            {pending && activeModes.includes(value) && <Loader2 className="size-3 animate-spin" />}
          </Button>
        ))}
        <span className="text-xs text-muted-foreground">{t(`wp.modeHint.${mode}`)}</span>
      </div>

      {variantError && <p role="alert" className="mt-3 text-xs text-destructive">{variantError}</p>}

      {editing ? (
        <div className="mt-4 space-y-3">
          <Textarea
            value={editDraft}
            onChange={(event) => setEditDraft(event.target.value)}
            rows={18}
            className="min-h-[360px] font-mono text-xs leading-relaxed"
            disabled={savingEdit}
          />
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={savingEdit}
              onClick={() => setEditing(false)}
            >
              <X className="size-3.5" />
              {t("c.cancel")}
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={savingEdit || !editDraft.trim()}
              onClick={() => void saveEditedWriteup()}
            >
              {savingEdit ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
              {t("wp.save")}
            </Button>
          </div>
        </div>
      ) : isLoading ? <div className="p-8 text-center"><Loader2 className="mx-auto size-5 animate-spin text-muted-foreground" /></div> : error ? (
        <div className="mt-4 rounded-lg border border-dashed border-border/60 p-6 text-center">
          <p role="alert" className="text-xs text-destructive">{t("wp.loadFailed")}</p>
          <Button size="sm" variant="ghost" className="mt-2 text-xs" onClick={() => void mutate()}>{t("wp.retry")}</Button>
        </div>
      ) : writeup ? (
        <>
          <p className="mt-1 font-mono text-[11px] text-muted-foreground/60">
            {t("wp.generatedAt", { time: clockOf(writeup.created_at) })}
          </p>
          <div className="mt-4 max-h-[560px] overflow-y-auto rounded-lg border border-border/50 bg-background/40 p-4">
            <MarkdownView content={writeup.markdown} components={markdownComponents} />
          </div>
        </>
      ) : (
        <div className="mt-4 rounded-lg border border-dashed border-border/60 bg-background/30 p-8 text-center">
          {selectedPending ? (
            <p className="flex items-center justify-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" />
              {t("wp.pendingHint")}
            </p>
          ) : (
            <div className="space-y-2 text-xs text-muted-foreground">
              <p>{t("wp.missing", { mode: t(`wp.mode.${mode}`) })}</p>
              {variants[mode === "submit" ? "rookie" : "submit"]?.markdown ? (
                <p>{t("wp.otherAvailable", { mode: t(`wp.mode.${mode === "submit" ? "rookie" : "submit"}`) })}</p>
              ) : <p>{solved ? t("wp.hintSolved") : t("wp.hintUnsolved")}</p>}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
