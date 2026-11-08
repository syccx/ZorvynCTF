"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { fetchEvents, type CairnEvent } from "@/lib/cairn";
import { clockOf } from "@/lib/events";
import { useLang, type DictKey } from "@/lib/i18n";
import { useEventStream } from "@/lib/use-event-stream";

interface LiveProcessSheetProps {
  projectId: string | null;
  title?: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

interface OutputLine {
  id: number;
  at: string;
  type: string;
  text: string;
}

const TYPE_STYLE: Record<string, string> = {
  assistant: "text-foreground/90",
  thinking: "text-violet-300",
  tool: "text-amber-300",
  system: "text-muted-foreground",
  result: "text-emerald-300",
};

const TYPE_BADGE: Record<string, DictKey> = {
  assistant: "lp.type.assistant",
  thinking: "lp.type.thinking",
  tool: "lp.type.tool",
  system: "lp.type.system",
  result: "lp.type.result",
};

const BACKFILL_LIMIT = 80;
const MAX_LINES = 600;

function toLine(event: CairnEvent): OutputLine | null {
  if (event.kind !== "task.output") return null;
  return {
    id: event.id,
    at: event.created_at,
    type: String(event.payload?.type ?? "system"),
    text: String(event.payload?.text ?? ""),
  };
}

function toLines(events: CairnEvent[]): OutputLine[] {
  return events
    .map(toLine)
    .filter((line): line is OutputLine => line !== null);
}

/** 终端风实时日志：SSE 推送 task.output 事件流，展示 Claude 攻题的思考与工具调用。 */
export function LiveProcessSheet({ projectId, title, open, onOpenChange }: LiveProcessSheetProps) {
  const { t } = useLang();
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {projectId && (
        <DialogContent className="max-w-[min(90vw,64rem)] gap-0 overflow-hidden border-primary/30 bg-card/95 p-0 font-mono shadow-[0_24px_60px_-24px_oklch(0.06_0.02_250/90%)]">
          <LiveProcessBody projectId={projectId} title={title} />
        </DialogContent>
      )}
    </Dialog>
  );
}

/** 只在抽屉真正打开时挂载：SSE 订阅随开随断，不空耗连接。 */
function LiveProcessBody({ projectId, title }: { projectId: string; title?: string }) {
  const { t } = useLang();
  const [lines, setLines] = useState<OutputLine[]>([]);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickToBottomRef = useRef(true);

  // 首开回填：拉最近的输出作为初始画面，之后的增量全靠 SSE。
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const tail = await fetchEvents({
          project_id: projectId,
          latest: true,
          limit: BACKFILL_LIMIT,
        });
        if (cancelled) return;
        const fresh = toLines(tail);
        // SSE 可能已先推了几条进来——按 id 合并去重，别把新行冲掉。
        setLines((prev) => {
          if (prev.length === 0) return fresh;
          const seen = new Set(fresh.map((line) => line.id));
          const merged = [...fresh, ...prev.filter((line) => !seen.has(line.id))];
          merged.sort((a, b) => a.id - b.id);
          return merged.slice(-MAX_LINES);
        });
        stickToBottomRef.current = true;
      } catch {
        // 回填失败就等 SSE 推送，不阻塞。
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const { connected: live } = useEventStream({
    project_id: projectId,
    include_kind: "task.output",
    onEvent: (event) => {
      const line = toLine(event);
      if (!line) return;
      setLines((prev) => {
        if (prev.some((existing) => existing.id === line.id)) return prev;
        return [...prev, line].slice(-MAX_LINES);
      });
    },
  });

  useEffect(() => {
    const node = scrollRef.current;
    if (node && stickToBottomRef.current) {
      node.scrollTop = node.scrollHeight;
    }
  }, [lines]);

  const handleScroll = () => {
    const node = scrollRef.current;
    if (!node) return;
    stickToBottomRef.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
  };

  const reset = useCallback(() => {
    setLines([]);
    stickToBottomRef.current = true;
  }, []);

  return (
    <>
      <DialogHeader className="border-b border-primary/20 bg-black/40 px-4 py-3">
        <DialogTitle className="flex items-center gap-2 text-sm text-primary">
          <span
            className={`inline-block size-2 rounded-full ${
              live ? "animate-pulse bg-success" : "bg-warning"
            }`}
          />
          {t("lp.title", { name: title ?? projectId })}
          <span className="ml-auto text-[11px] font-normal text-muted-foreground">
            {live
              ? t("lp.count", { n: lines.length })
              : t("lp.count.polling", { n: lines.length })}
          </span>
        </DialogTitle>
        <DialogDescription className="text-xs text-muted-foreground">
          {t("lp.desc")}
        </DialogDescription>
      </DialogHeader>
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="h-[75vh] space-y-1 overflow-y-auto bg-black/60 px-4 py-3 text-xs leading-relaxed"
      >
        {lines.length === 0 ? (
          <p className="py-10 text-center text-muted-foreground">
            {t("lp.waiting")}
          </p>
        ) : (
          lines.map((line) => (
            <div key={line.id} className="flex gap-2">
              <span className="shrink-0 select-none text-[11px] text-muted-foreground/60">
                {clockOf(line.at)}
              </span>
              <span
                className={`shrink-0 select-none rounded-sm px-1 text-[11px] leading-5 ${
                  TYPE_STYLE[line.type] ?? "text-muted-foreground"
                } bg-white/5`}
              >
                {TYPE_BADGE[line.type] ? t(TYPE_BADGE[line.type]) : line.type}
              </span>
              <span className={`whitespace-pre-wrap break-words ${TYPE_STYLE[line.type] ?? ""}`}>
                {line.text}
              </span>
            </div>
          ))
        )}
      </div>
      <div className="flex items-center justify-between border-t border-primary/20 bg-black/40 px-4 py-2">
        <span className="text-[11px] text-muted-foreground">{t("lp.follow")}</span>
        <Button variant="ghost" size="sm" className="h-7 font-mono text-xs" onClick={reset}>
          {t("lp.clear")}
        </Button>
      </div>
    </>
  );
}
