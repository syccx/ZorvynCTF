"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Loader2, MessageCircleQuestion, Send, Trash2 } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Components } from "react-markdown";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { clockOf } from "@/lib/events";
import { clearChallengeQa, fetchChallengeQa } from "@/lib/cairn";
import { useLang } from "@/lib/i18n";

// 沿用 WP 面板的 Markdown 风格，保持阅读一致。
const MD_COMPONENTS: Components = {
  h2: (props) => (
    <h2 className="mt-4 border-l-2 border-primary/60 pl-2 font-mono text-sm font-bold text-primary first:mt-0" {...props} />
  ),
  h3: (props) => <h3 className="mt-3 font-mono text-[13px] font-semibold text-foreground" {...props} />,
  p: (props) => <p className="my-2 text-[13px] leading-relaxed text-foreground/85" {...props} />,
  ul: (props) => <ul className="my-2 list-disc space-y-1 pl-5 text-[13px] text-foreground/85" {...props} />,
  ol: (props) => <ol className="my-2 list-decimal space-y-1 pl-5 text-[13px] text-foreground/85" {...props} />,
  strong: (props) => <strong className="font-semibold text-primary" {...props} />,
  a: (props) => <a className="text-primary underline underline-offset-2" target="_blank" rel="noreferrer" {...props} />,
  blockquote: (props) => (
    <blockquote className="my-2 border-l-2 border-border bg-muted/30 px-3 py-2 text-xs italic text-muted-foreground" {...props} />
  ),
  pre: (props) => (
    <pre className="my-2 overflow-auto rounded-lg border border-border/60 bg-background/70 p-3 font-mono text-xs leading-relaxed [&_code]:bg-transparent [&_code]:!text-foreground/90" {...props} />
  ),
  code: (props) => <code className="rounded bg-muted/60 px-1 py-0.5 font-mono text-[12px] text-primary" {...props} />,
  table: (props) => <table className="my-2 w-full border-collapse text-xs" {...props} />,
  th: (props) => (
    <th className="border border-border/60 bg-muted/50 px-2 py-1.5 text-left font-mono text-[12px] text-foreground" {...props} />
  ),
  td: (props) => <td className="border border-border/60 px-2 py-1.5 align-top text-foreground/85" {...props} />,
  hr: () => <hr className="my-3 border-border/60" />,
};

interface QaPanelProps {
  challengeId: string;
}

export function QaPanel({ challengeId }: QaPanelProps) {
  const { t } = useLang();
  const [question, setQuestion] = React.useState("");
  const [pending, setPending] = React.useState(false);
  const [live, setLive] = React.useState<{ question: string; answer: string; model: string } | null>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);

  // 历史（后端倒序返回）→ 界面正序展示。
  const { data: history, isLoading, mutate } = useSWR(
    ["challenge-qa", challengeId],
    () => fetchChallengeQa(challengeId),
    { refreshInterval: pending ? 0 : 15000 },
  );
  const ordered = React.useMemo(() => (history ? [...history].reverse() : []), [history]);

  React.useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [ordered.length, pending, live]);

  async function runAsk() {
    const q = question.trim();
    if (!q || pending) return;
    setPending(true);
    setLive({ question: q, answer: "", model: "" });
    setQuestion("");
    try {
      // 流式端点：逐 token 更新气泡，完成后历史里会出现同一条，再切回历史视图。
      const resp = await fetch(`/api/cairn/challenges/${challengeId}/ask/stream`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ question: q }),
      });
      if (!resp.ok || !resp.body) {
        const detail = await resp.text().catch(() => "");
        throw new Error(detail || `HTTP ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() ?? "";
        for (const chunk of chunks) {
          const line = chunk.split("\n").find((l) => l.startsWith("data:"));
          if (!line) continue;
          const event = JSON.parse(line.slice(5).trim());
          if (event.type === "delta") {
            setLive((prev) =>
              prev ? { ...prev, answer: prev.answer + event.text } : prev
            );
          } else if (event.type === "done") {
            setLive((prev) => (prev ? { ...prev, model: event.model ?? "" } : prev));
          } else if (event.type === "error") {
            throw new Error(event.message || "stream error");
          }
        }
      }
      await mutate();
      setLive(null);
    } catch (err) {
      toast.error(t("cd.qa.failed"), {
        description: err instanceof Error ? err.message : String(err),
      });
      // 已有部分流式文本则保留展示；空回答则收起气泡。
      setLive((prev) => (prev && prev.answer ? prev : null));
      await mutate();
    } finally {
      setPending(false);
    }
  }

  async function runClear() {
    try {
      await clearChallengeQa(challengeId);
      setLive(null);
      await mutate();
    } catch (err) {
      toast.error(t("cd.qa.clearFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    }
  }

  return (
    <Card className="glass-card rounded-xl p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <MessageCircleQuestion className="size-4 text-primary" />
          <h2 className="font-mono text-sm font-semibold">{t("cd.qa.title")}</h2>
          {ordered.length > 0 && (
            <Badge variant="outline" className="font-mono text-[11px] text-muted-foreground">
              {ordered.length}
            </Badge>
          )}
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="h-7 font-mono text-xs text-muted-foreground"
          disabled={pending || (!history && !live) || ordered.length + (live ? 1 : 0) === 0}
          onClick={runClear}
        >
          <Trash2 className="size-3.5" />
          {t("cd.qa.clear")}
        </Button>
      </div>
      <p className="mt-1 text-[11px] text-muted-foreground/70">{t("cd.qa.hint")}</p>

      <div ref={scrollRef} className="mt-3 max-h-[480px] space-y-3 overflow-y-auto rounded-lg border border-border/50 bg-background/40 p-4">
        {isLoading ? (
          <Loader2 className="mx-auto size-4 animate-spin text-muted-foreground" />
        ) : ordered.length === 0 && !live ? (
          <p className="py-8 text-center text-xs text-muted-foreground/70">{t("cd.qa.empty")}</p>
        ) : (
          <>
            {ordered.map((item) => (
              <div key={item.id} className="space-y-2">
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-lg rounded-br-sm border border-primary/30 bg-primary/10 px-3 py-2 text-[13px] text-foreground">
                    {item.question}
                  </div>
                </div>
                <div className="flex justify-start">
                  <div className="max-w-[90%] rounded-lg rounded-bl-sm border border-border/60 bg-muted/30 px-3 py-2">
                    <div className="mb-1 flex items-center gap-2 font-mono text-[10px] text-muted-foreground/60">
                      <span>{item.model || "AI"}</span>
                      <span>·</span>
                      <span>{clockOf(item.created_at)}</span>
                    </div>
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>
                      {item.answer}
                    </ReactMarkdown>
                  </div>
                </div>
              </div>
            ))}
            {live && (
              <div className="space-y-2">
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-lg rounded-br-sm border border-primary/30 bg-primary/10 px-3 py-2 text-[13px] text-foreground">
                    {live.question}
                  </div>
                </div>
                <div className="flex justify-start">
                  <div className="max-w-[90%] rounded-lg rounded-bl-sm border border-border/60 bg-muted/30 px-3 py-2">
                    {pending && !live.answer ? (
                      <p className="flex items-center gap-2 py-1 text-xs text-muted-foreground">
                        <Loader2 className="size-3.5 animate-spin" />
                        {t("cd.qa.thinking")}
                      </p>
                    ) : (
                      <>
                        {live.model && !pending && (
                          <div className="mb-1 flex items-center gap-2 font-mono text-[10px] text-muted-foreground/60">
                            <span>{live.model}</span>
                          </div>
                        )}
                        <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>
                          {live.answer}
                        </ReactMarkdown>
                        {pending && (
                          <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-primary align-middle" />
                        )}
                      </>
                    )}
                  </div>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      <div className="mt-3 flex items-end gap-2">
        <Textarea
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              runAsk();
            }
          }}
          placeholder={t("cd.qa.placeholder")}
          rows={2}
          className="min-h-0 flex-1 resize-none border-border/60 bg-background/50 font-mono text-[13px]"
          disabled={pending}
        />
        <Button size="sm" className="h-9 font-mono text-xs" disabled={pending || !question.trim()} onClick={runAsk}>
          {pending ? <Loader2 className="size-3.5 animate-spin" /> : <Send className="size-3.5" />}
          {t("cd.qa.ask")}
        </Button>
      </div>
    </Card>
  );
}
