"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Calendar, Clock, Copy, RefreshCw, ScrollText, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { fetchLlmRecords, fetchSystemLogs } from "@/lib/zorvyn";
import { cn } from "@/lib/utils";

const LOG_FILES = [
  { key: "dispatcher-error", label: "Dispatcher 日志" },
  { key: "server-error", label: "Server 日志" },
  { key: "web", label: "Web 日志" },
  { key: "web-error", label: "Web 错误" },
  { key: "server", label: "Server Stdout" },
  { key: "dispatcher", label: "Dispatcher Stdout" },
] as const;

const TIMESTAMP_RE = /\[(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2}:\d{2})\]/;

function extractTimestamp(line: string): string | null {
  const m = line.match(TIMESTAMP_RE);
  return m ? `${m[1]} ${m[2]}` : null;
}

function detectLevel(line: string): "ERROR" | "WARNING" | "INFO" {
  if (/\b(ERROR|CRITICAL|Traceback|Exception)\b/.test(line)) return "ERROR";
  if (/\bWARNING\b/.test(line)) return "WARNING";
  return "INFO";
}

function todayDateStr(): string {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export default function LogsPage() {
  const [tab, setTab] = React.useState<"logs" | "llm">("logs");
  const [logFile, setLogFile] = React.useState<string>("dispatcher-error");
  const [filter, setFilter] = React.useState("");
  const [level, setLevel] = React.useState<"ALL" | "ERROR" | "WARNING" | "INFO">("ALL");
  const [sinceDate, setSinceDate] = React.useState<string>("");
  const [sinceTime, setSinceTime] = React.useState<string>("00:00");
  const [fontSize, setFontSize] = React.useState<"sm" | "md" | "lg">("md");

  const logsSwr = useSWR(
    tab === "logs" ? ["system-logs", logFile] : null,
    () => fetchSystemLogs(logFile, 500),
    { refreshInterval: 5000, revalidateOnFocus: false },
  );

  const llmSwr = useSWR(
    tab === "llm" ? ["llm-records"] : null,
    () => fetchLlmRecords(100),
    { refreshInterval: 5000, revalidateOnFocus: false },
  );

  const filteredLines = React.useMemo(() => {
    const raw = logsSwr.data?.lines ?? [];
    const q = filter.trim().toLowerCase();
    const cutoff = sinceDate ? `${sinceDate} ${sinceTime || "00:00"}:00` : "";

    const out: { idx: number; text: string; level: "ERROR" | "WARNING" | "INFO" }[] = [];
    let lastTs = "";
    for (let i = 0; i < raw.length; i++) {
      const line = raw[i];
      const ts = extractTimestamp(line);
      if (ts) lastTs = ts;
      if (cutoff && lastTs && lastTs < cutoff) continue;
      const lv = detectLevel(line);
      if (level !== "ALL" && lv !== level) continue;
      if (q && !line.toLowerCase().includes(q)) continue;
      out.push({ idx: i + 1, text: line, level: lv });
    }
    return out;
  }, [logsSwr.data, filter, level, sinceDate, sinceTime]);

  function applyQuickRange(mode: "all" | "today" | "1h") {
    if (mode === "all") {
      setSinceDate("");
      setSinceTime("00:00");
      return;
    }
    if (mode === "today") {
      setSinceDate(todayDateStr());
      setSinceTime("00:00");
      return;
    }
    const d = new Date(Date.now() - 3600 * 1000);
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    setSinceDate(`${y}-${m}-${day}`);
    setSinceTime(`${hh}:${mm}`);
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-mono text-lg font-bold tracking-tight">
            运行日志与 LLM 调用记录
          </h1>
          <p className="mt-1 text-xs text-muted-foreground">
            支持按日期与起始时间、日志级别和关键字快速筛选，告别密密麻麻的纯文本刷屏。
          </p>
        </div>
        <div className="inline-flex rounded-lg border border-border bg-muted/40 p-1">
          <button
            type="button"
            onClick={() => setTab("logs")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
              tab === "logs"
                ? "bg-white/[0.1] text-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <ScrollText className="size-3.5" />
            运行日志
          </button>
          <button
            type="button"
            onClick={() => setTab("llm")}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
              tab === "llm"
                ? "bg-white/[0.1] text-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Sparkles className="size-3.5" />
            LLM 记录
          </button>
        </div>
      </div>

      {tab === "logs" ? (
        <Card className="glass-card space-y-4 rounded-xl p-5">
          {/* Row 1: Log file selector + Copy/Refresh */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {LOG_FILES.map((item) => (
                <Button
                  key={item.key}
                  type="button"
                  size="sm"
                  variant={logFile === item.key ? "default" : "outline"}
                  onClick={() => setLogFile(item.key)}
                  className="h-7 px-2.5 text-xs"
                >
                  {item.label}
                </Button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <div className="inline-flex rounded-md border border-border bg-muted/30 p-0.5 text-[11px]">
                {(
                  [
                    ["sm", "小"],
                    ["md", "中"],
                    ["lg", "大"],
                  ] as const
                ).map(([k, lbl]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setFontSize(k)}
                    className={cn(
                      "rounded px-2 py-0.5 transition-colors",
                      fontSize === k
                        ? "bg-white/[0.12] text-foreground"
                        : "text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-xs"
                onClick={async () => {
                  await navigator.clipboard.writeText(filteredLines.map((l) => l.text).join("\n"));
                  toast.success(`已复制 ${filteredLines.length} 行日志`);
                }}
              >
                <Copy className="size-3.5" />
                复制
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8 gap-1.5 text-xs"
                onClick={() => logsSwr.mutate()}
              >
                <RefreshCw
                  className={cn("size-3.5", logsSwr.isValidating && "animate-spin")}
                />
                刷新
              </Button>
            </div>
          </div>

          {/* Row 2: Calendar date/time picker + level + keyword */}
          <div className="flex flex-wrap items-center gap-2.5 rounded-lg border border-border/70 bg-muted/20 p-2.5">
            <div className="flex items-center gap-1.5">
              <Calendar className="size-3.5 text-muted-foreground" />
              <input
                type="date"
                value={sinceDate}
                onChange={(e) => setSinceDate(e.target.value)}
                className="h-8 rounded-md border border-border bg-background px-2 font-mono text-xs text-foreground"
                aria-label="起始日期"
              />
            </div>
            <div className="flex items-center gap-1.5">
              <Clock className="size-3.5 text-muted-foreground" />
              <input
                type="time"
                value={sinceTime}
                onChange={(e) => setSinceTime(e.target.value)}
                className="h-8 rounded-md border border-border bg-background px-2 font-mono text-xs text-foreground"
                aria-label="起始时间"
              />
            </div>
            <div className="flex items-center gap-1">
              <Button type="button" size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => applyQuickRange("all")}>
                全部
              </Button>
              <Button type="button" size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => applyQuickRange("today")}>
                今天
              </Button>
              <Button type="button" size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => applyQuickRange("1h")}>
                近 1 小时
              </Button>
            </div>
            <span className="hidden h-4 w-px bg-border sm:inline-block" />
            <div className="flex items-center gap-1">
              {(["ALL", "ERROR", "WARNING", "INFO"] as const).map((lv) => (
                <button
                  key={lv}
                  type="button"
                  onClick={() => setLevel(lv)}
                  className={cn(
                    "rounded-md px-2 py-1 font-mono text-[11px] transition-colors",
                    level === lv
                      ? "bg-white/[0.12] text-foreground"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {lv}
                </button>
              ))}
            </div>
            <Input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="关键字过滤..."
              className="ml-auto h-8 w-44 text-xs"
            />
          </div>

          {/* Log lines viewer */}
          <div
            className={cn(
              "max-h-[65vh] overflow-auto rounded-lg border border-border/70 bg-[#0b0b0d] p-3 font-mono",
              fontSize === "sm" && "text-xs leading-6",
              fontSize === "md" && "text-[13px] leading-6",
              fontSize === "lg" && "text-sm leading-7",
            )}
          >
            {logsSwr.isLoading ? (
              <div className="py-10 text-center text-muted-foreground">加载日志中...</div>
            ) : !logsSwr.data?.exists ? (
              <div className="py-10 text-center text-muted-foreground">
                日志文件不存在：{logsSwr.data?.filename ?? logFile}
              </div>
            ) : filteredLines.length === 0 ? (
              <div className="py-10 text-center text-muted-foreground">
                当前时间范围或筛选条件下无匹配日志
              </div>
            ) : (
              <div className="divide-y divide-white/[0.04]">
                {filteredLines.map((item) => (
                  <div
                    key={item.idx}
                    className="flex gap-3 py-1.5 hover:bg-white/[0.03]"
                  >
                    <span className="w-9 shrink-0 select-none text-right text-[11px] text-muted-foreground/45">
                      {item.idx}
                    </span>
                    <span
                      className={cn(
                        "min-w-0 break-all whitespace-pre-wrap",
                        item.level === "ERROR" && "text-red-400",
                        item.level === "WARNING" && "text-amber-300/90",
                        item.level === "INFO" && "text-zinc-200",
                      )}
                    >
                      {item.text}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Card>
      ) : (
        <Card className="glass-card space-y-4 rounded-xl p-5">
          <div className="flex items-center justify-between">
            <span className="font-mono text-xs text-muted-foreground">
              最近 {llmSwr.data?.records.length ?? 0} 条记录
            </span>
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-8 gap-1.5 text-xs"
              onClick={() => llmSwr.mutate()}
            >
              <RefreshCw
                className={cn("size-3.5", llmSwr.isValidating && "animate-spin")}
              />
              刷新
            </Button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead>
                <tr className="border-b border-border/60 text-[11px] text-muted-foreground">
                  <th className="py-2 pr-3">时间</th>
                  <th className="py-2 pr-3">事件</th>
                  <th className="py-2 pr-3">项目 / Intent</th>
                  <th className="py-2 pr-3">Worker</th>
                  <th className="py-2 pr-3">Tokens</th>
                  <th className="py-2 pr-3">费用</th>
                  <th className="py-2">终止原因 / 错误</th>
                </tr>
              </thead>
              <tbody>
                {(llmSwr.data?.records ?? []).map((rec) => (
                  <tr
                    key={rec.id}
                    className="border-b border-border/30 align-top hover:bg-muted/20"
                  >
                    <td className="py-2 pr-3 whitespace-nowrap text-muted-foreground">
                      {rec.created_at.replace("T", " ").replace("Z", "")}
                    </td>
                    <td className="py-2 pr-3 whitespace-nowrap">
                      <span
                        className={cn(
                          "rounded px-1.5 py-0.5 text-[10px]",
                          rec.kind === "task.failed"
                            ? "bg-destructive/20 text-destructive"
                            : rec.kind === "intent.concluded"
                              ? "bg-emerald-500/15 text-emerald-400"
                              : "bg-primary/15 text-primary",
                        )}
                      >
                        {rec.kind}
                      </span>
                    </td>
                    <td className="py-2 pr-3 whitespace-nowrap">
                      {rec.project_id ?? "-"}
                      {rec.intent_id ? ` / ${rec.intent_id}` : ""}
                    </td>
                    <td className="py-2 pr-3 whitespace-nowrap">
                      {rec.worker ?? "-"}
                    </td>
                    <td className="py-2 pr-3 whitespace-nowrap">
                      {rec.total_tokens ?? "-"}
                    </td>
                    <td className="py-2 pr-3 whitespace-nowrap">
                      {typeof rec.cost_usd === "number"
                        ? `$${rec.cost_usd.toFixed(4)}`
                        : "-"}
                    </td>
                    <td className="py-2 text-[11px] text-muted-foreground">
                      {rec.terminal_reason ? `[${rec.terminal_reason}] ` : ""}
                      {rec.error ?? ""}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
