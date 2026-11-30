"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { Copy, Download, Search } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { fetchEvents, type ZorvynEvent } from "@/lib/zorvyn";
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
  clock: string;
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

// 面板尺寸（用户可拖右下角自由调整），按项目记忆在 localStorage。
const SIZE_KEY = "zorvyn.liveProcess.size";

function loadSavedSize(): { w: number; h: number } | null {
  try {
    const raw = localStorage.getItem(SIZE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { w?: number; h?: number };
    if (typeof parsed.w !== "number" || typeof parsed.h !== "number") return null;
    return { w: parsed.w, h: parsed.h };
  } catch {
    return null;
  }
}

function saveSize(size: { w: number; h: number }) {
  try {
    localStorage.setItem(SIZE_KEY, JSON.stringify(size));
  } catch {
    // localStorage 不可用（隐私窗口等）就不记，本次会话内仍然有效。
  }
}

function toLine(event: ZorvynEvent): OutputLine | null {
  if (event.kind !== "task.output") return null;
  return {
    id: event.id,
    at: event.created_at,
    clock: clockOf(event.created_at),
    type: String(event.payload?.type ?? "system"),
    text: String(event.payload?.text ?? ""),
  };
}

const LiveProcessRow = memo(function LiveProcessRow({
  line,
  badgeLabel,
}: {
  line: OutputLine;
  badgeLabel: string;
}) {
  return (
    <div className="flex gap-2">
      <span className="shrink-0 select-none text-[11px] text-muted-foreground/60">
        {line.clock}
      </span>
      <span
        className={`shrink-0 select-none rounded-sm px-1 text-[11px] leading-5 ${
          TYPE_STYLE[line.type] ?? "text-muted-foreground"
        } bg-white/5`}
      >
        {badgeLabel}
      </span>
      <span className={`whitespace-pre-wrap break-words ${TYPE_STYLE[line.type] ?? ""}`}>
        {line.text}
      </span>
    </div>
  );
});

function toLines(events: ZorvynEvent[]): OutputLine[] {
  return events
    .map(toLine)
    .filter((line): line is OutputLine => line !== null);
}

/** 终端风实时日志：SSE 推送 task.output 事件流，展示 Claude 攻题的思考与工具调用。 */
export function LiveProcessSheet({ projectId, title, open, onOpenChange }: LiveProcessSheetProps) {
  // 拖拽调宽高：状态挂 Dialog 层（尺寸跨项目共享），双击角标恢复默认。
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const resizeRef = useRef<{ startX: number; startY: number; startW: number; startH: number } | null>(null);
  const dragCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    if (open) setSize(loadSavedSize());
    else dragCleanupRef.current?.();
  }, [open]);

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.();
    };
  }, []);

  const onResizeStart = (e: React.MouseEvent) => {
    e.preventDefault();
    dragCleanupRef.current?.();
    const base = size ?? { w: window.innerWidth * 0.9, h: window.innerHeight * 0.82 };
    resizeRef.current = { startX: e.clientX, startY: e.clientY, startW: base.w, startH: base.h };
    setSize(base);

    const onMove = (ev: MouseEvent) => {
      const start = resizeRef.current;
      if (!start) return;
      const w = Math.min(Math.max(start.startW + (ev.clientX - start.startX), 420), window.innerWidth - 32);
      const h = Math.min(Math.max(start.startH + (ev.clientY - start.startY), 240), window.innerHeight - 48);
      setSize({ w, h });
    };
    const cleanup = () => {
      resizeRef.current = null;
      document.removeEventListener("mousemove", onMove);
      document.removeEventListener("mouseup", onUp);
      if (dragCleanupRef.current === cleanup) {
        dragCleanupRef.current = null;
      }
    };
    const onUp = () => {
      cleanup();
      setSize((current) => {
        if (current) saveSize(current);
        return current;
      });
    };
    dragCleanupRef.current = cleanup;
    document.addEventListener("mousemove", onMove);
    document.addEventListener("mouseup", onUp);
  };

  const resetSize = () => {
    setSize(null);
    saveSize({ w: Math.round(window.innerWidth * 0.9), h: Math.round(window.innerHeight * 0.82) });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {projectId && (
        <DialogContent
          className="grid-rows-[auto_1fr_auto] gap-0 overflow-hidden border-primary/30 bg-card/95 p-0 font-mono shadow-[0_24px_60px_-24px_oklch(0.06_0.02_250/90%)] sm:max-w-[calc(100%-2rem)]"
          style={
            size
              ? { width: size.w, height: size.h, maxWidth: "none", maxHeight: "none" }
              : { width: "min(90vw, 64rem)", height: "82vh" }
          }
        >
          <LiveProcessBody projectId={projectId} title={title} />
          <div
            title="拖拽调整大小 · 双击恢复默认"
            onMouseDown={onResizeStart}
            onDoubleClick={resetSize}
            className="absolute bottom-0 right-0 z-10 size-5 cursor-nwse-resize touch-none select-none"
            style={{
              background:
                "linear-gradient(135deg, transparent 0 55%, currentColor 55% 62%, transparent 62% 72%, currentColor 72% 79%, transparent 79%)",
              opacity: 0.45,
            }}
          />
        </DialogContent>
      )}
    </Dialog>
  );
}

/** 只在抽屉真正打开时挂载：SSE 订阅随开随断，不空耗连接。 */
function LiveProcessBody({ projectId, title }: { projectId: string; title?: string }) {
  const { t } = useLang();
  const [lines, setLines] = useState<OutputLine[]>([]);
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [keyword, setKeyword] = useState<string>("");
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const stickToBottomRef = useRef(true);

  const filteredLines = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    return lines.filter((line) => {
      if (typeFilter !== "all" && line.type !== typeFilter) return false;
      if (q && !line.text.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [lines, typeFilter, keyword]);

  const formatPlainLog = useCallback(
    () =>
      filteredLines
        .map((line) => `[${line.clock}] [${line.type}] ${line.text}`)
        .join("\n"),
    [filteredLines],
  );

  const copyAll = useCallback(async () => {
    if (filteredLines.length === 0) return;
    try {
      await navigator.clipboard.writeText(formatPlainLog());
      toast.success(t("lp.copied", { n: filteredLines.length }));
    } catch {
      toast.error(t("c.error"));
    }
  }, [filteredLines.length, formatPlainLog, t]);

  const downloadLog = useCallback(() => {
    if (filteredLines.length === 0) return;
    const blob = new Blob([formatPlainLog()], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${(title ?? projectId).replace(/[^\w.-]+/g, "_")}.log`;
    a.click();
    URL.revokeObjectURL(url);
  }, [filteredLines.length, formatPlainLog, projectId, title]);

  // 首开回填：拉最近的输出作为初始画面，之后的增量全靠 SSE。
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const tail = await fetchEvents({
          project_id: projectId,
          include_kind: "task.output",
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
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap items-center gap-1">
            {(["all", "tool", "thinking", "assistant", "result", "system"] as const).map((kind) => (
              <button
                key={kind}
                type="button"
                onClick={() => setTypeFilter(kind)}
                className={`rounded border px-2 py-0.5 font-mono text-[11px] transition-colors ${
                  typeFilter === kind
                    ? "border-primary/60 bg-primary/15 text-primary"
                    : "border-border/50 text-muted-foreground hover:text-foreground"
                }`}
              >
                {kind === "all" ? t("lp.filter.all") : t(TYPE_BADGE[kind])}
              </button>
            ))}
          </div>
          <div className="relative ml-auto min-w-[160px] flex-1 sm:max-w-[240px]">
            <Search className="pointer-events-none absolute left-2 top-1/2 size-3 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
              placeholder={t("lp.searchPlaceholder")}
              className="h-7 bg-background/60 pl-7 font-mono text-[11px]"
            />
          </div>
        </div>
      </DialogHeader>
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="min-h-0 flex-1 space-y-1 overflow-y-auto bg-black/60 px-4 py-3 text-xs leading-relaxed"
      >
        {lines.length === 0 ? (
          <p className="py-10 text-center text-muted-foreground">
            {t("lp.waiting")}
          </p>
        ) : filteredLines.length === 0 ? (
          <p className="py-10 text-center text-muted-foreground">
            {t("lp.noMatch")}
          </p>
        ) : (
          filteredLines.map((line) => (
            <LiveProcessRow
              key={line.id}
              line={line}
              badgeLabel={TYPE_BADGE[line.type] ? t(TYPE_BADGE[line.type]) : line.type}
            />
          ))
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-primary/20 bg-black/40 px-4 py-2">
        <span className="text-[11px] text-muted-foreground">{t("lp.follow")}</span>
        <div className="flex items-center gap-1.5">
          <Button
            variant="ghost"
            size="sm"
            className="h-7 font-mono text-xs"
            disabled={filteredLines.length === 0}
            onClick={() => void copyAll()}
          >
            <Copy className="size-3" />
            {t("lp.copyAll")}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="h-7 font-mono text-xs"
            disabled={filteredLines.length === 0}
            onClick={downloadLog}
          >
            <Download className="size-3" />
            {t("lp.downloadLog")}
          </Button>
          <Button variant="ghost" size="sm" className="h-7 font-mono text-xs" onClick={reset}>
            {t("lp.clear")}
          </Button>
        </div>
      </div>
    </>
  );
}
