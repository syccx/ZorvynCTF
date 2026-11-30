"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Loader2, MessageCircleQuestion, Send, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { MarkdownView } from "@/components/markdown-view";
import { clockOf } from "@/lib/events";
import { clearChallengeQa, fetchChallengeQa, type ChallengeQa } from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

const QaHistoryItem = React.memo(function QaHistoryItem({ item }: { item: ChallengeQa }) {
  return (
    <div className="space-y-2">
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
          <MarkdownView content={item.answer} />
        </div>
      </div>
    </div>
  );
});

interface QaPanelProps {
  challengeId: string;
}

export function QaPanel({ challengeId }: QaPanelProps) {
  const { t } = useLang();
  const [question, setQuestion] = React.useState("");
  const [pending, setPending] = React.useState(false);
  const [clearConfirmOpen, setClearConfirmOpen] = React.useState(false);
  const [live, setLive] = React.useState<{ question: string; answer: string; model: string } | null>(null);
  const scrollRef = React.useRef<HTMLDivElement>(null);
  const abortRef = React.useRef<AbortController | null>(null);
  const rafRef = React.useRef<number | null>(null);
  const liveAnswerRef = React.useRef("");

  React.useEffect(() => {
    return () => {
      abortRef.current?.abort();
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, []);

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
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    liveAnswerRef.current = "";
    setPending(true);
    setLive({ question: q, answer: "", model: "" });
    setQuestion("");

    const flushLive = () => {
      rafRef.current = null;
      const text = liveAnswerRef.current;
      setLive((prev) => (prev ? { ...prev, answer: text } : prev));
    };

    try {
      // 流式端点：按动画帧节流合并 token 更新，切换/卸载时自动 abort 上游流。
      const resp = await fetch(`/api/zorvyn/challenges/${challengeId}/ask/stream`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ question: q }),
        signal: controller.signal,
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
            liveAnswerRef.current += event.text;
            if (rafRef.current === null) {
              rafRef.current = requestAnimationFrame(flushLive);
            }
          } else if (event.type === "done") {
            if (rafRef.current !== null) {
              cancelAnimationFrame(rafRef.current);
              rafRef.current = null;
            }
            const finalAnswer = liveAnswerRef.current;
            setLive((prev) =>
              prev ? { ...prev, answer: finalAnswer, model: event.model ?? "" } : prev
            );
          } else if (event.type === "error") {
            throw new Error(event.message || "stream error");
          }
        }
      }
      await mutate();
      setLive(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      toast.error(t("cd.qa.failed"), {
        description: err instanceof Error ? err.message : String(err),
      });
      // 已有部分流式文本则保留展示；空回答则收起气泡。
      setLive((prev) => (prev && prev.answer ? prev : null));
      await mutate();
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
      if (!controller.signal.aborted) {
        setPending(false);
      }
    }
  }

  async function runClear() {
    abortRef.current?.abort();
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
          onClick={() => setClearConfirmOpen(true)}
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
              <QaHistoryItem key={item.id} item={item} />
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
                        <MarkdownView content={live.answer} />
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

      <ConfirmDialog
        open={clearConfirmOpen}
        onOpenChange={setClearConfirmOpen}
        title={t("cd.qa.clear")}
        description={t("cd.qa.hint")}
        destructive
        onConfirm={runClear}
      />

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
