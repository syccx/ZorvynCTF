"use client";

import * as React from "react";
import { Brain, Loader2, Terminal } from "lucide-react";
import { fetchEvents, type ZorvynEvent } from "@/lib/zorvyn";
import { clockOf } from "@/lib/events";
import { useLang } from "@/lib/i18n";

/**
 * 过程轨：攻击图 Drawer 里某个 intent 执行期间 agent 的思考与命令。
 *
 * 数据全部来自现成 /events 接口，不加新端点：
 * - task.dispatched / task.finished 带 intent_id + task_type + created_at → 切时间窗
 * - task.output 带 task_type（无 intent_id）→ 按 created_at 落进对应窗口
 *
 * 拉取策略：该 intent 的窗口可能很短而全项目事件很多，一次 latest 拉取只回
 * 最近 N 条——所以用「往前翻页」循环（since_id 游标）直到覆盖窗口起点或拉满
 * 上限，保证长任务的早期输出也能回来。
 */

interface TrailProps {
  projectId: string;
  intentId: string;
  /** 窗口下界（含），来自 task.dispatched.created_at；缺省表示该 intent 尚未派发。 */
  windowStart: string | null;
  /** 窗口上界（含），来自 task.finished.created_at；null = 仍在执行，拉到现在。 */
  windowEnd: string | null;
}

interface TrailLine {
  id: number;
  at: string;
  type: string;
  text: string;
}

const PAGE_LIMIT = 400; // 单页事件数（/events 上限 500，留余量）
const MAX_PAGES = 6; // 最多往前翻 6 页（2400 条）防拉爆
const MAX_LINES = 200; // 窗口内最多展示的行数（超出提示去实时过程看全量）

const TYPE_META: Record<string, { icon: React.ElementType; className: string }> = {
  thinking: { icon: Brain, className: "text-violet-300" },
  tool: { icon: Terminal, className: "text-amber-300" },
  assistant: { icon: Brain, className: "text-foreground/85" },
  result: { icon: Terminal, className: "text-emerald-300" },
};

function inWindow(at: string, start: string | null, end: string | null): boolean {
  if (start !== null && at < start) return false;
  if (end !== null && at > end) return false;
  return true;
}

function toLine(event: ZorvynEvent): TrailLine | null {
  if (event.kind !== "task.output") return null;
  const text = String(event.payload?.text ?? "").trim();
  if (!text) return null;
  return {
    id: event.id,
    at: event.created_at,
    type: String(event.payload?.type ?? "system"),
    text,
  };
}

export function IntentProcessTrail({ projectId, intentId, windowStart, windowEnd }: TrailProps) {
  const { t } = useLang();
  const [lines, setLines] = React.useState<TrailLine[] | null>(null);
  const [earlierCount, setEarlierCount] = React.useState(0);
  const [loading, setLoading] = React.useState(false);

  React.useEffect(() => {
    if (windowStart === null) {
      setLines([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const byId = new Map<number, ZorvynEvent>();
        let beforeId: number | undefined = undefined;
        let pages = 0;
        while (pages < MAX_PAGES) {
          const batch = await fetchEvents({
            project_id: projectId,
            include_kind: "task.output",
            limit: PAGE_LIMIT,
            ...(beforeId === undefined ? { latest: true } : { before_id: beforeId }),
          });
          if (batch.length === 0) break;
          for (const item of batch) {
            byId.set(item.id, item);
          }
          const oldestItem = batch[0];
          if (oldestItem.id <= 1 || (beforeId !== undefined && oldestItem.id >= beforeId)) {
            break;
          }
          beforeId = oldestItem.id;
          pages += 1;
          // 已翻到窗口起点之前或不足一页 → 够了
          if (oldestItem.created_at < windowStart || batch.length < PAGE_LIMIT) break;
        }
        if (cancelled) return;
        const inRange = Array.from(byId.values())
          .sort((a, b) => a.id - b.id)
          .filter((e) => e.kind === "task.output" && inWindow(e.created_at, windowStart, windowEnd))
          .map(toLine)
          .filter((line): line is TrailLine => line !== null);
        // 早期记录太多时保留窗口尾部（贴近结论的过程更有用），计数提示
        const kept = inRange.slice(-MAX_LINES);
        setEarlierCount(Math.max(0, inRange.length - kept.length));
        setLines(kept);
      } catch {
        if (!cancelled) setLines([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, intentId, windowStart, windowEnd]);

  if (windowStart === null) {
    return (
      <p className="font-mono text-[11px] text-muted-foreground">
        {t("cd.drawer.processEmpty")}
      </p>
    );
  }

  if (loading || lines === null) {
    return (
      <div className="flex items-center gap-2 py-3 font-mono text-[11px] text-muted-foreground">
        <Loader2 className="size-3 animate-spin" />
        {t("cd.drawer.process")}…
      </div>
    );
  }

  if (lines.length === 0) {
    return (
      <p className="font-mono text-[11px] text-muted-foreground">
        {t("cd.drawer.processEmpty")}
      </p>
    );
  }

  return (
    <div className="space-y-1">
      {earlierCount > 0 && (
        <p className="font-mono text-[10.5px] text-muted-foreground/70">
          {t("cd.drawer.processMore", { n: earlierCount })}
        </p>
      )}
      <div className="max-h-72 space-y-1 overflow-y-auto rounded-lg border border-border/40 bg-black/25 p-2">
        {lines.map((line) => {
          const meta = TYPE_META[line.type] ?? { icon: Terminal, className: "text-muted-foreground" };
          const Icon = meta.icon;
          return (
            <div key={line.id} className="flex gap-2 font-mono text-[11px] leading-relaxed">
              <span className="shrink-0 select-none text-muted-foreground/50">
                {clockOf(line.at)}
              </span>
              <Icon className={`mt-0.5 size-3 shrink-0 ${meta.className}`} />
              <span className="whitespace-pre-wrap break-words text-foreground/85">
                {line.text.length > 240 ? `${line.text.slice(0, 240)}…` : line.text}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
