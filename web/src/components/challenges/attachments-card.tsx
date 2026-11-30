"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { FolderDown, Loader2, Paperclip, Trash2, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  deleteAttachment,
  fetchAttachments,
  uploadAttachment,
  type ChallengeAttachment,
} from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

export function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

// 附件的容器内落点，与后端 CONTAINER_MOUNT_POINT 对应；上传后自动注入的 hint 里也会写。
const CONTAINER_MOUNT_POINT = "/home/kali/attachments";

export function AttachmentsCard({ challengeId }: { challengeId: string }) {
  const { t } = useLang();
  const inputRef = React.useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = React.useState(false);
  const [deletingId, setDeletingId] = React.useState<string | null>(null);
  const { data: attachments, mutate } = useSWR(
    ["attachments", challengeId],
    () => fetchAttachments(challengeId),
    { refreshInterval: 10000 },
  );
  const items = attachments ?? [];

  async function handleFiles(files: FileList | null) {
    if (!files?.length) return;
    setUploading(true);
    let ok = 0;
    for (const file of Array.from(files)) {
      try {
        await uploadAttachment(challengeId, file);
        ok += 1;
      } catch (err) {
        toast.error(t("att.uploadFailed", { name: file.name }), {
          description: err instanceof Error ? err.message : String(err),
        });
      }
    }
    setUploading(false);
    if (inputRef.current) inputRef.current.value = "";
    if (ok > 0) {
      toast.success(t("att.uploadedToast", { n: ok }), {
        description: t("att.uploadedDesc", { mount: CONTAINER_MOUNT_POINT }),
      });
      mutate();
    }
  }

  async function handleDelete(item: ChallengeAttachment) {
    setDeletingId(item.id);
    try {
      await deleteAttachment(item.id);
      toast.success(t("att.deletedToast"));
      mutate();
    } catch (err) {
      toast.error(t("att.deleteFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <Card className="glass-card rounded-xl p-5 lg:col-span-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-1.5 font-mono text-sm font-semibold">
            <Paperclip className="size-4 text-primary" />
            {t("att.title")}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">
            {t("att.descPre")}
            <code className="rounded bg-muted/60 px-1 py-0.5 font-mono text-[11px]">
              {CONTAINER_MOUNT_POINT}
            </code>{" "}
            {t("att.descPost")}
          </p>
        </div>
        <Button
          size="sm"
          className="font-mono text-xs"
          disabled={uploading}
          onClick={() => inputRef.current?.click()}
        >
          {uploading ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <Upload className="size-3.5" />
          )}
          {t("att.upload")}
        </Button>
        <input
          ref={inputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(event) => void handleFiles(event.target.files)}
        />
      </div>
      {items.length === 0 ? (
        <p className="py-6 text-center text-xs text-muted-foreground/70">
          {t("att.empty")}
        </p>
      ) : (
        <div className="mt-4 space-y-2">
          {items.map((item) => (
            <div
              key={item.id}
              className="flex flex-wrap items-center gap-2 rounded-lg border border-border/60 bg-background/40 px-3 py-2"
            >
              <FolderDown className="size-3.5 shrink-0 text-muted-foreground" />
              <span className="min-w-0 flex-1 truncate font-mono text-xs" title={item.filename}>
                {item.filename}
              </span>
              <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                {formatBytes(item.size)}
                {item.sha256 ? ` · sha256 ${item.sha256.slice(0, 8)}…` : ""}
              </span>
              <Button
                variant="ghost"
                size="icon"
                className="size-7 text-muted-foreground hover:text-destructive"
                aria-label={t("att.deleteAria", { name: item.filename })}
                disabled={deletingId !== null}
                onClick={() => void handleDelete(item)}
              >
                {deletingId === item.id ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Trash2 className="size-3.5" />
                )}
              </Button>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}
