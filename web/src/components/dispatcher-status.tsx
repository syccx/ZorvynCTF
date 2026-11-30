"use client";

import * as React from "react";
import Link from "next/link";
import useSWR from "swr";
import { AlertTriangle, Bot, Cpu, Radio } from "lucide-react";
import { cn } from "@/lib/utils";
import { fetchDispatcherStatus } from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

/** Poll the dispatcher heartbeat (config-poll based liveness). */
export function useDispatcherStatus(pollMs = 8000) {
  const { data } = useSWR("dispatcher-status", fetchDispatcherStatus, {
    refreshInterval: pollMs,
  });
  return data ?? null;
}

/**
 * Warn about the two silent-failure modes a CTF operator hits first:
 * no model configured at all, or the dispatcher process not running.
 */
export function DispatcherBanner({
  status,
  showOffline = true,
  className,
}: {
  status: ReturnType<typeof useDispatcherStatus>;
  showOffline?: boolean;
  className?: string;
}) {
  const { t } = useLang();
  if (!status) return null;

  if (status.enabled_workers === 0) {
    return (
      <div
        className={cn(
          "flex flex-wrap items-center gap-2 rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-sm text-warning",
          className,
        )}
      >
        <Cpu className="size-4 shrink-0" />
        <span>{t("ds.banner.noModels")}</span>
        <Link href="/workers" className="font-mono text-xs underline underline-offset-4">
          {t("ds.banner.goWorkers")}
        </Link>
      </div>
    );
  }

  if (showOffline && !status.online) {
    return (
      <div
        className={cn(
          "flex flex-wrap items-center gap-2 rounded-xl border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm text-destructive",
          className,
        )}
      >
        <AlertTriangle className="size-4 shrink-0" />
        <span>{t("ds.banner.offline", { n: Math.max(30, status.interval * 4) })}</span>
        <span className="font-mono text-xs text-destructive/70">
          uv run zorvyn dispatch --server http://127.0.0.1:8000
        </span>
      </div>
    );
  }

  return null;
}

/** Compact online indicator for page headers. */
export function DispatcherChip({
  status,
  className,
}: {
  status: ReturnType<typeof useDispatcherStatus>;
  className?: string;
}) {
  const { t } = useLang();
  const online = status?.online ?? false;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[11px]",
        online
          ? "border-success/40 bg-success/10 text-success"
          : "border-destructive/40 bg-destructive/10 text-destructive",
        className,
      )}
      title={
        status
          ? t("ds.heartbeat", {
              n: status.online ? (status.seconds_since_poll ?? "—") : "—",
              m: status.enabled_workers,
            })
          : undefined
      }
    >
      {online ? <Radio className="size-3 animate-pulse" /> : <Bot className="size-3" />}
      Dispatcher {online ? t("ds.word.online") : t("ds.word.offline")}
    </span>
  );
}
