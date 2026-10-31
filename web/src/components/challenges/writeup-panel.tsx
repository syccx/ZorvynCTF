"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import {
  Download,
  FileText,
  Loader2,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Components } from "react-markdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { clockOf } from "@/lib/events";
import { fetchWriteup, fetchWriteupStatus, generateWriteup } from "@/lib/cairn";
import { useLang } from "@/lib/i18n";

// 与生成端约定好的 Markdown 风格（标题、代码块、GFM 表格）逐一定制样式。
const MD_COMPONENTS: Components = {
  h2: (props) => (
    <h2
      className="mt-6 border-l-2 border-primary/60 pl-2 font-mono text-sm font-bold text-primary first:mt-0"
      {...props}
    />
  ),
  h3: (props) => <h3 className="mt-4 font-mono text-[13px] font-semibold text-foreground" {...props} />,
  p: (props) => <p className="my-2 text-[13px] leading-relaxed text-foreground/85" {...props} />,
  ul: (props) => <ul className="my-2 list-disc space-y-1 pl-5 text-[13px] text-foreground/85" {...props} />,
  ol: (props) => <ol className="my-2 list-decimal space-y-1 pl-5 text-[13px] text-foreground/85" {...props} />,
  strong: (props) => <strong className="font-semibold text-primary" {...props} />,
  a: (props) => <a className="text-primary underline underline-offset-2" target="_blank" rel="noreferrer" {...props} />,
  blockquote: (props) => (
    <blockquote
      className="my-3 border-l-2 border-border bg-muted/30 px-3 py-2 text-xs italic text-muted-foreground"
      {...props}
    />
  ),
  pre: (props) => (
    <pre
      className="my-3 overflow-auto rounded-lg border border-border/60 bg-background/70 p-3 font-mono text-xs leading-relaxed [&_code]:bg-transparent [&_code]:!text-foreground/90"
      {...props}
    />
  ),
  code: (props) => <code className="rounded bg-muted/60 px-1 py-0.5 font-mono text-[12px] text-primary" {...props} />,
  table: (props) => <table className="my-3 w-full border-collapse text-xs" {...props} />,
  th: (props) => (
    <th className="border border-border/60 bg-muted/50 px-2 py-1.5 text-left font-mono text-[12px] text-foreground" {...props} />
  ),
  td: (props) => <td className="border border-border/60 px-2 py-1.5 align-top text-foreground/85" {...props} />,
  hr: () => <hr className="my-4 border-border/60" />,
};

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
  const { t } = useLang();
  const [pending, setPending] = React.useState(false);
  const [elapsed, setElapsed] = React.useState(0);
  // flag 确认后后端在后台线程自动起草 WP：还没有内容时每 3s 探一次。
  const { data: writeup, isLoading, mutate } = useSWR(
    ["writeup", challengeId],
    () => fetchWriteup(challengeId),
    {
      refreshInterval: (latest) => (latest || (!solved && !pending) ? 0 : 3000),
    },
  );

  // 页面打开时如果自动生成正在后台进行，直接进入「生成中」状态。
  React.useEffect(() => {
    if (pending || writeup || !solved) return;
    let cancelled = false;
    fetchWriteupStatus(challengeId)
      .then((status) => {
        if (!cancelled && status.status === "generating") {
          setElapsed(0);
          setPending(true);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [pending, writeup, solved, challengeId]);

  // 生成期间：秒表 + 每 3s 探一次任务状态，结束即刷新正文并提示。
  React.useEffect(() => {
    if (!pending) return;
    const tick = setInterval(() => setElapsed((s) => s + 1), 1000);
    const check = setInterval(async () => {
      try {
        const status = await fetchWriteupStatus(challengeId);
        if (status.status !== "generating") {
          setPending(false);
          const fresh = await mutate();
          toast.success(fresh ? t("wp.done") : t("wp.doneGeneric"), {
            description:
              fresh?.generated_by === "llm"
                ? t("wp.modelBy", { model: fresh.model })
                : fresh
                  ? t("wp.autoMode")
                  : undefined,
          });
        }
      } catch {
        /* 网络抖动下轮再探 */
      }
    }, 3000);
    return () => {
      clearInterval(tick);
      clearInterval(check);
    };
  }, [pending, challengeId, mutate]);

  async function runGenerate() {
    try {
      const result = await generateWriteup(challengeId);
      setElapsed(0);
      setPending(true);
      if (result.already_running) toast.info(t("wp.alreadyRunning"));
    } catch (err) {
      toast.error(t("wp.genFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    }
  }

  if (isLoading) {
    return (
      <div className="glass-card rounded-xl p-8 text-center">
        <Loader2 className="mx-auto size-5 animate-spin text-muted-foreground" />
      </div>
    );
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
        <div className="flex gap-2">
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
          <Button
            size="sm"
            className="border-success/40 bg-success/10 font-mono text-xs text-success hover:bg-success/20"
            variant="outline"
            disabled={!writeup}
            asChild
          >
            <a href={`/api/cairn/challenges/${challengeId}/writeup.docx`} download>
              <Download className="size-3.5" />
              {t("wp.download")}
            </a>
          </Button>
        </div>
      </div>

      {writeup ? (
        <>
          <p className="mt-1 font-mono text-[11px] text-muted-foreground/60">
            {t("wp.generatedAt", { time: clockOf(writeup.created_at) })}
          </p>
          <div className="mt-4 max-h-[560px] overflow-y-auto rounded-lg border border-border/50 bg-background/40 p-4">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>
              {writeup.markdown}
            </ReactMarkdown>
          </div>
        </>
      ) : (
        <div className="mt-4 rounded-lg border border-dashed border-border/60 bg-background/30 p-8 text-center">
          {pending ? (
            <p className="flex items-center justify-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="size-3.5 animate-spin" />
              {t("wp.pendingHint")}
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">
              {solved ? t("wp.hintSolved") : t("wp.hintUnsolved")}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
