"use client";

import useSWR from "swr";
import { BarChart3, Cpu } from "lucide-react";
import { Card } from "@/components/ui/card";
import { fetchStatsOverview } from "@/lib/zorvyn";

/** 仪表盘：各分类解题率 + 各 Worker/模型执行效率统计。 */
export function AiOverviewCard() {
  const { data } = useSWR("stats-overview", fetchStatsOverview, {
    refreshInterval: 30_000,
  });

  if (!data || (data.by_category.length === 0 && data.by_worker.length === 0)) {
    return null;
  }

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card className="gem-card rounded-xl p-5">
        <div className="mb-3.5 flex items-center gap-2">
          <BarChart3 className="size-4 text-muted-foreground" />
          <h2 className="font-mono text-sm font-semibold">各赛道解题率</h2>
        </div>
        <div className="space-y-3">
          {data.by_category.map((row) => {
            const pct = row.total > 0 ? Math.round((row.solved / row.total) * 100) : 0;
            return (
              <div key={row.category} className="space-y-1">
                <div className="flex items-center justify-between font-mono text-xs">
                  <span className="uppercase text-foreground/90">{row.category}</span>
                  <span className="tabular-nums text-muted-foreground">
                    <span className="font-semibold text-success">{row.solved}</span> / {row.total} ({pct}%)
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-border/60 dark:bg-white/[0.08]">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      pct === 100 ? "bg-success" : "bg-foreground/75 dark:bg-zinc-200"
                    }`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      <Card className="gem-card rounded-xl p-5">
        <div className="mb-3.5 flex items-center gap-2">
          <Cpu className="size-4 text-muted-foreground" />
          <h2 className="font-mono text-sm font-semibold">算力节点执行统计</h2>
        </div>
        {data.by_worker.length === 0 ? (
          <p className="py-6 text-center font-mono text-xs text-muted-foreground">
            暂无已完成的节点执行记录
          </p>
        ) : (
          <div className="space-y-2.5">
            {data.by_worker.map((w) => {
              const rate = w.tasks > 0 ? Math.round((w.succeeded / w.tasks) * 100) : 0;
              return (
                <div
                  key={w.worker}
                  className="flex items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/25 px-3 py-2 font-mono text-xs"
                >
                  <span className="truncate font-medium text-foreground">{w.worker}</span>
                  <div className="flex shrink-0 items-center gap-3 tabular-nums text-muted-foreground">
                    <span>{w.tasks} 次</span>
                    <span className="text-success">{rate}% 有效</span>
                    <span>均耗时 {w.avg_duration_s}s</span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
