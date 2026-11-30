"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Globe, RefreshCw, Search, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  clearTrafficRecords,
  fetchTrafficDetail,
  fetchTrafficList,
  type TrafficDetail,
} from "@/lib/cairn";
import { cn } from "@/lib/utils";

export default function TrafficPage() {
  const [query, setQuery] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState("");
  const [selectedId, setSelectedId] = React.useState<number | null>(null);
  const [detail, setDetail] = React.useState<TrafficDetail | null>(null);

  const swr = useSWR(
    ["traffic", query, statusFilter],
    () => fetchTrafficList({ q: query || undefined, status: statusFilter || undefined, limit: 150 }),
    { refreshInterval: 5000, revalidateOnFocus: false },
  );

  async function selectRecord(id: number) {
    setSelectedId(id);
    try {
      const d = await fetchTrafficDetail(id);
      setDetail(d);
    } catch (err) {
      toast.error("加载报文详情失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    }
  }

  async function handleClear() {
    if (!window.confirm("确认清空全部已录制的 HTTP 流量记录？")) return;
    try {
      const res = await clearTrafficRecords();
      toast.success(`已清空 ${res.deleted} 条流量记录`);
      setSelectedId(null);
      setDetail(null);
      await swr.mutate();
    } catch (err) {
      toast.error("清空失败", {
        description: err instanceof Error ? err.message : String(err),
      });
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 font-mono text-lg font-bold tracking-tight">
            <Globe className="size-5 text-primary" />
            HTTP 流量录制与检索
          </h1>
          <p className="mt-1 text-xs text-muted-foreground">
            按 URL、请求体/响应体内容、状态码（如 200 / 4xx / 5xx）检索容器内录制的 Web 流量。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="gap-1.5 font-mono text-xs"
            onClick={() => swr.mutate()}
          >
            <RefreshCw className={cn("size-3.5", swr.isValidating && "animate-spin")} />
            刷新
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="gap-1.5 font-mono text-xs text-destructive"
            onClick={() => void handleClear()}
          >
            <Trash2 className="size-3.5" />
            清空
          </Button>
        </div>
      </div>

      <Card className="glass-card space-y-4 rounded-xl p-5">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-3.5 text-muted-foreground" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索路径、请求体或响应体关键字..."
              className="h-8 pl-8 font-mono text-xs"
            />
          </div>
          {["", "2xx", "3xx", "4xx", "5xx"].map((bucket) => (
            <Button
              key={bucket || "all"}
              type="button"
              size="sm"
              variant={statusFilter === bucket ? "default" : "outline"}
              onClick={() => setStatusFilter(bucket)}
              className="h-8 px-2.5 font-mono text-xs"
            >
              {bucket || "全部"}
            </Button>
          ))}
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <div className="max-h-[60vh] overflow-auto rounded-lg border border-border/50">
            <table className="w-full text-left font-mono text-xs">
              <thead>
                <tr className="border-b border-border/60 bg-muted/20 text-[11px] text-muted-foreground">
                  <th className="px-2.5 py-2">方法</th>
                  <th className="px-2.5 py-2">状态</th>
                  <th className="px-2.5 py-2">路径</th>
                  <th className="px-2.5 py-2 text-right">长度</th>
                </tr>
              </thead>
              <tbody>
                {(swr.data?.items ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-10 text-center text-muted-foreground">
                      暂无流量记录（容器内可使用 ctf-http-record 自动录制）
                    </td>
                  </tr>
                ) : (
                  (swr.data?.items ?? []).map((item) => (
                    <tr
                      key={item.id}
                      onClick={() => void selectRecord(item.id)}
                      className={cn(
                        "cursor-pointer border-b border-border/30 hover:bg-muted/30",
                        selectedId === item.id && "bg-primary/10",
                      )}
                    >
                      <td className="px-2.5 py-1.5 font-semibold">{item.method}</td>
                      <td className="px-2.5 py-1.5">
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 text-[10px]",
                            item.status_code >= 500
                              ? "bg-destructive/20 text-destructive"
                              : item.status_code >= 400
                                ? "bg-amber-500/20 text-amber-400"
                                : "bg-emerald-500/15 text-emerald-400",
                          )}
                        >
                          {item.status_code}
                        </span>
                      </td>
                      <td className="max-w-[260px] truncate px-2.5 py-1.5" title={item.url}>
                        {item.path}
                      </td>
                      <td className="px-2.5 py-1.5 text-right text-muted-foreground">
                        {item.resp_length} B
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="max-h-[60vh] overflow-auto rounded-lg border border-border/50 bg-black/40 p-4 font-mono text-[11px]">
            {!detail ? (
              <div className="py-10 text-center text-muted-foreground">
                点击左侧记录查看完整请求与响应报文
              </div>
            ) : (
              <div className="space-y-4">
                <div>
                  <div className="text-primary font-semibold">
                    {detail.method} {detail.url} → {detail.status_code} ({detail.duration_ms}ms)
                  </div>
                </div>
                <div>
                  <div className="mb-1 text-[10px] uppercase text-muted-foreground">Request Headers</div>
                  <pre className="whitespace-pre-wrap break-all text-foreground/85">{detail.req_headers || "(empty)"}</pre>
                </div>
                {detail.req_body && (
                  <div>
                    <div className="mb-1 text-[10px] uppercase text-muted-foreground">Request Body</div>
                    <pre className="whitespace-pre-wrap break-all text-foreground/85">{detail.req_body}</pre>
                  </div>
                )}
                <div>
                  <div className="mb-1 text-[10px] uppercase text-muted-foreground">Response Headers</div>
                  <pre className="whitespace-pre-wrap break-all text-foreground/85">{detail.resp_headers || "(empty)"}</pre>
                </div>
                <div>
                  <div className="mb-1 text-[10px] uppercase text-muted-foreground">Response Body</div>
                  <pre className="whitespace-pre-wrap break-all text-foreground/90">{detail.resp_body || "(empty)"}</pre>
                </div>
              </div>
            )}
          </div>
        </div>
      </Card>
    </div>
  );
}
