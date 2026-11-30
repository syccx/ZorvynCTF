"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Archive, ChevronRight, Copy, Download, Eye, FileCode2, FileText, Folder, FolderOpen, Image as ImageIcon, Loader2, Play, RefreshCw, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  fetchWorkspaceFiles,
  fetchWorkspacePreview,
  retestChallengeExploit,
  type WorkspacePreviewResponse,
} from "@/lib/zorvyn";
import { downloadFromApi } from "@/lib/download";
import { useLang } from "@/lib/i18n";

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${bytes} B`;
}

function isImagePath(p: string): boolean {
  return /\.(png|jpe?g|webp|gif)$/i.test(p);
}

export function WorkspaceCard({ challengeId }: { challengeId: string }) {
  const { t } = useLang();
  const [liveRefresh, setLiveRefresh] = React.useState(true);
  const { data, isLoading, mutate, isValidating } = useSWR(
    ["workspace-files", challengeId],
    () => fetchWorkspaceFiles(challengeId),
    {
      refreshInterval: liveRefresh ? 5000 : 0,
      revalidateOnFocus: false,
    },
  );
  const [downloading, setDownloading] = React.useState<string | null>(null);
  const [previewPath, setPreviewPath] = React.useState<string | null>(null);
  const [previewData, setPreviewData] = React.useState<WorkspacePreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = React.useState(false);
  const [currentDir, setCurrentDir] = React.useState<string>("");
  const [fileQuery, setFileQuery] = React.useState<string>("");

  const imageFiles = React.useMemo(
    () => (data?.files ?? []).filter((f) => isImagePath(f.path)).slice(0, 12),
    [data],
  );

  const dirView = React.useMemo(() => {
    const all = data?.files ?? [];
    const q = fileQuery.trim().toLowerCase();
    if (q) {
      return {
        folders: [] as { name: string; fullPath: string; count: number }[],
        files: all.filter((f) => f.path.toLowerCase().includes(q)),
      };
    }
    const prefix = currentDir ? `${currentDir}/` : "";
    const folderCounts = new Map<string, number>();
    const directFiles: typeof all = [];
    for (const f of all) {
      if (prefix && !f.path.startsWith(prefix)) continue;
      const rest = prefix ? f.path.slice(prefix.length) : f.path;
      const slash = rest.indexOf("/");
      if (slash === -1) {
        directFiles.push(f);
      } else {
        const sub = rest.slice(0, slash);
        folderCounts.set(sub, (folderCounts.get(sub) ?? 0) + 1);
      }
    }
    const folders = Array.from(folderCounts.entries())
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([name, count]) => ({
        name,
        fullPath: currentDir ? `${currentDir}/${name}` : name,
        count,
      }));
    return { folders, files: directFiles };
  }, [data, currentDir, fileQuery]);

  function inlineUrl(filePath: string): string {
    return `/api/zorvyn/challenges/${encodeURIComponent(challengeId)}/workspace/download?path=${encodeURIComponent(filePath)}&inline=1`;
  }

  async function handleDownload(filePath: string) {
    setDownloading(filePath);
    try {
      const name = filePath.split("/").pop() || "workspace-file";
      await downloadFromApi(
        `/api/zorvyn/challenges/${encodeURIComponent(challengeId)}/workspace/download?path=${encodeURIComponent(filePath)}`,
        name,
      );
    } catch (err) {
      toast.error(t("ws.downloadFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setDownloading(null);
    }
  }

  async function handlePreview(filePath: string) {
    setPreviewPath(filePath);
    setPreviewData(null);
    if (isImagePath(filePath)) {
      setPreviewLoading(false);
      return;
    }
    setPreviewLoading(true);
    try {
      const res = await fetchWorkspacePreview(challengeId, filePath);
      setPreviewData(res);
    } catch (err) {
      toast.error(t("ws.previewFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
      setPreviewPath(null);
    } finally {
      setPreviewLoading(false);
    }
  }

  return (
    <Card className="glass-card rounded-xl p-5 lg:col-span-2">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
            <FolderOpen className="size-4 text-primary" />
            {t("ws.title")}
            {data?.available && (
              <span className="font-mono text-[11px] font-normal text-muted-foreground">
                ({data.files.length})
              </span>
            )}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">{t("ws.desc")}</p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="gap-1.5 font-mono text-xs"
            onClick={async () => {
              const toastId = toast.loading("正在重跑工作区 Exp...");
              try {
                const res = await retestChallengeExploit(challengeId);
                if (res.detected_flags.length > 0) {
                  toast.success(`复验命中 Flag：${res.detected_flags.join(", ")}`, {
                    id: toastId,
                    duration: 8000,
                  });
                } else if (res.ok) {
                  toast.success(`Exp 执行完成 (${res.duration_ms}ms)，未检测到新 Flag`, {
                    id: toastId,
                  });
                } else {
                  toast.error(`Exp 退出码 ${res.exit_code}`, {
                    id: toastId,
                    description: (res.stderr || res.stdout || "").slice(0, 180),
                  });
                }
              } catch (err) {
                toast.error("复验失败", {
                  id: toastId,
                  description: err instanceof Error ? err.message : String(err),
                });
              }
            }}
          >
            <Play className="size-3.5" />
            重跑 Exp
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="gap-1.5 font-mono text-xs"
            onClick={async () => {
              try {
                await downloadFromApi(
                  `/api/zorvyn/challenges/${encodeURIComponent(challengeId)}/archive.zip`,
                  `${challengeId}-archive.zip`,
                );
              } catch (err) {
                toast.error("导出归档失败", {
                  description: err instanceof Error ? err.message : String(err),
                });
              }
            }}
          >
            <Archive className="size-3.5" />
            归档 .zip
          </Button>
          <Button
            type="button"
            size="sm"
            variant={liveRefresh ? "default" : "outline"}
            className="gap-1.5 font-mono text-xs"
            onClick={() => setLiveRefresh((v) => !v)}
          >
            <span className={`size-1.5 rounded-full ${liveRefresh ? "bg-emerald-400 animate-pulse" : "bg-muted-foreground/50"}`} />
            {liveRefresh ? "实时 5s" : "已暂停"}
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="font-mono text-xs"
            disabled={isValidating}
            onClick={() => void mutate()}
          >
            {isValidating ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <RefreshCw className="size-3.5" />
            )}
            {t("ws.refresh")}
          </Button>
        </div>
      </div>

      {imageFiles.length > 0 && (
        <div className="mt-3 space-y-2">
          <div className="font-mono text-[11px] text-muted-foreground">
            图片产物实时预览 ({imageFiles.length})
          </div>
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-4">
            {imageFiles.map((img) => (
              <button
                key={img.path}
                type="button"
                onClick={() => void handlePreview(img.path)}
                className="group overflow-hidden rounded-lg border border-border/60 bg-black/40 text-left transition-colors hover:border-white/25"
              >
                <div className="aspect-video w-full overflow-hidden bg-black/60">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={inlineUrl(img.path)}
                    alt={img.path}
                    loading="lazy"
                    className="h-full w-full object-contain transition-transform duration-200 group-hover:scale-105"
                  />
                </div>
                <div className="truncate px-2 py-1 font-mono text-[10px] text-muted-foreground group-hover:text-foreground">
                  {img.path}
                </div>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="mt-3">
        {isLoading ? (
          <div className="py-6 text-center">
            <Loader2 className="mx-auto size-4 animate-spin text-muted-foreground" />
          </div>
        ) : !data ? null : !data.available ? (
          <p className="rounded-lg border border-dashed border-border/60 bg-background/30 py-6 text-center font-mono text-xs text-muted-foreground">
            {t("ws.unavailable", { reason: data.reason ?? "unavailable" })}
          </p>
        ) : data.files.length === 0 ? (
          <p className="rounded-lg border border-dashed border-border/60 bg-background/30 py-6 text-center text-xs text-muted-foreground/75">
            {t("ws.empty")}
          </p>
        ) : (
          <div className="space-y-2">
            {/* 目录面包屑 + 文件名过滤 */}
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/20 px-3 py-1.5">
              <div className="flex flex-wrap items-center gap-1 font-mono text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setCurrentDir("");
                    setFileQuery("");
                  }}
                  className="text-muted-foreground hover:text-foreground"
                >
                  /workspace
                </button>
                {currentDir
                  .split("/")
                  .filter(Boolean)
                  .map((seg, idx, arr) => {
                    const target = arr.slice(0, idx + 1).join("/");
                    return (
                      <React.Fragment key={target}>
                        <ChevronRight className="size-3 text-muted-foreground/50" />
                        <button
                          type="button"
                          onClick={() => {
                            setCurrentDir(target);
                            setFileQuery("");
                          }}
                          className={
                            idx === arr.length - 1
                              ? "font-semibold text-foreground"
                              : "text-muted-foreground hover:text-foreground"
                          }
                        >
                          {seg}
                        </button>
                      </React.Fragment>
                    );
                  })}
              </div>
              <div className="relative w-44">
                <Search className="pointer-events-none absolute left-2 top-2 size-3 text-muted-foreground" />
                <Input
                  value={fileQuery}
                  onChange={(e) => setFileQuery(e.target.value)}
                  placeholder="搜索产物..."
                  className="h-7 pl-7 font-mono text-[11px]"
                />
              </div>
            </div>

            <div className="max-h-80 divide-y divide-border/50 overflow-y-auto rounded-lg border border-border/60 bg-background/40">
              {currentDir && !fileQuery.trim() && (
                <button
                  type="button"
                  onClick={() => {
                    const parts = currentDir.split("/").filter(Boolean);
                    parts.pop();
                    setCurrentDir(parts.join("/"));
                  }}
                  className="flex w-full items-center gap-2 px-3 py-2 text-left font-mono text-xs text-muted-foreground hover:bg-white/[0.04] hover:text-foreground"
                >
                  <Folder className="size-3.5 text-amber-400/80" />
                  <span>..</span>
                </button>
              )}
              {dirView.folders.map((folder) => (
                <button
                  key={folder.fullPath}
                  type="button"
                  onClick={() => setCurrentDir(folder.fullPath)}
                  className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs hover:bg-white/[0.04]"
                >
                  <span className="flex min-w-0 items-center gap-2 font-mono text-foreground/95">
                    <Folder className="size-3.5 shrink-0 text-amber-400" />
                    <span className="truncate">{folder.name}/</span>
                  </span>
                  <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                    {folder.count} 项
                  </span>
                </button>
              ))}
              {dirView.files.map((file) => {
                const displayName = fileQuery.trim()
                  ? file.path
                  : file.path.split("/").pop() || file.path;
                const isImg = isImagePath(file.path);
                const isCode = /\.(py|c|cpp|h|js|ts|sh|php|rb|go|rs)$/i.test(file.path);
                return (
                  <div
                    key={file.path}
                    className="flex items-center justify-between gap-2 px-3 py-2 text-xs hover:bg-white/[0.04]"
                  >
                    <button
                      type="button"
                      onClick={() => void handlePreview(file.path)}
                      className="flex min-w-0 flex-1 items-center gap-2 truncate text-left font-mono text-foreground/90 hover:text-foreground"
                    >
                      {isImg ? (
                        <ImageIcon className="size-3.5 shrink-0 text-emerald-400" />
                      ) : isCode ? (
                        <FileCode2 className="size-3.5 shrink-0 text-sky-400" />
                      ) : (
                        <FileText className="size-3.5 shrink-0 text-muted-foreground" />
                      )}
                      <span className="truncate">{displayName}</span>
                    </button>
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                      {formatSize(file.size)}
                    </span>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-7 px-2 font-mono text-[11px]"
                      onClick={() => void handlePreview(file.path)}
                    >
                      <Eye className="size-3" />
                      {t("ws.preview")}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="h-7 px-2 font-mono text-[11px]"
                      disabled={downloading === file.path}
                      onClick={() => void handleDownload(file.path)}
                    >
                      {downloading === file.path ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <Download className="size-3" />
                      )}
                      {t("ws.download")}
                    </Button>
                  </div>
                );
              })}
              {dirView.folders.length === 0 && dirView.files.length === 0 && (
                <div className="py-6 text-center font-mono text-xs text-muted-foreground">
                  当前目录无匹配产物
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      <Dialog open={previewPath !== null} onOpenChange={(open) => !open && setPreviewPath(null)}>
        <DialogContent className="flex max-h-[82vh] max-w-3xl flex-col">
          <DialogHeader>
            <DialogTitle className="truncate font-mono text-sm">
              {previewPath}
            </DialogTitle>
            <DialogDescription className="flex flex-wrap items-center gap-2 font-mono text-xs">
              {previewData && <span>{formatSize(previewData.size)}</span>}
              {previewData?.truncated && (
                <span className="text-amber-400">· {t("ws.previewTruncated")}</span>
              )}
            </DialogDescription>
          </DialogHeader>
          <div className="min-h-0 flex-1 overflow-auto rounded-lg border border-border/60 bg-black/60 p-3">
            {previewPath && isImagePath(previewPath) ? (
              <div className="flex items-center justify-center">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={inlineUrl(previewPath)}
                  alt={previewPath}
                  className="max-h-[65vh] max-w-full rounded object-contain"
                />
              </div>
            ) : previewLoading ? (
              <div className="py-12 text-center">
                <Loader2 className="mx-auto size-5 animate-spin text-muted-foreground" />
              </div>
            ) : previewData?.binary ? (
              <p className="py-10 text-center font-mono text-xs text-muted-foreground">
                {t("ws.previewBinary")}
              </p>
            ) : (
              <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-foreground/90">
                {previewData?.content ?? ""}
              </pre>
            )}
          </div>
          {previewPath && (
            <div className="flex justify-end gap-2 pt-1">
              {previewData && !previewData.binary && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="font-mono text-xs"
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(previewData.content);
                      toast.success(t("ws.previewCopied"));
                    } catch {
                      toast.error(t("c.error"));
                    }
                  }}
                >
                  <Copy className="size-3.5" />
                  {t("cd.candidates.copy")}
                </Button>
              )}
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="font-mono text-xs"
                disabled={downloading === previewPath}
                onClick={() => void handleDownload(previewPath)}
              >
                <Download className="size-3.5" />
                {t("ws.download")}
              </Button>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </Card>
  );
}
