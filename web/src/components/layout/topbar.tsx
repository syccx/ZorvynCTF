"use client";

import * as React from "react";
import Link from "next/link";
import useSWR from "swr";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import { fetchConfigVersion } from "@/lib/cairn";
import { useLang, type DictKey } from "@/lib/i18n";

const CRUMB_LABELS: Record<string, DictKey> = {
  dashboard: "nav.dashboard",
  challenges: "nav.challenges",
  knowledge: "nav.knowledge",
  workers: "nav.workers",
  settings: "nav.settings",
};

function useClock() {
  const [clock, setClock] = React.useState("");
  React.useEffect(() => {
    const tick = () =>
      setClock(new Date().toLocaleTimeString("zh-CN", { hour12: false }));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, []);
  return clock;
}

export function Topbar() {
  const pathname = usePathname();
  const clock = useClock();
  const { t } = useLang();
  const { data, error, isLoading } = useSWR("config-version", fetchConfigVersion, {
    refreshInterval: 10_000,
  });

  const state = isLoading ? "connecting" : error ? "offline" : "online";

  // Breadcrumb from the URL: known segments map to labels, dynamic ids
  // (e.g. ch_001) render as-is in dimmed mono.
  const segments = pathname.split("/").filter(Boolean);

  return (
    <header className="sticky top-0 z-20 flex h-12 items-center justify-between gap-3 border-b border-border/60 bg-background/95 px-6">
      <nav className="flex min-w-0 items-center gap-1 overflow-hidden font-mono text-[12px]">
        <span className="shrink-0 text-muted-foreground/40">~/cairn</span>
        {segments.map((segment, index) => {
          const label = CRUMB_LABELS[segment];
          const last = index === segments.length - 1;
          return (
            <React.Fragment key={index}>
              <span className="shrink-0 text-muted-foreground/30">/</span>
              {label && !last ? (
                <Link
                  href={`/${segments.slice(0, index + 1).join("/")}`}
                  className="shrink-0 text-muted-foreground/70 transition-colors hover:text-primary"
                >
                  {t(label)}
                </Link>
              ) : (
                <span
                  className={cn(
                    "truncate",
                    last ? "text-primary/90" : "shrink-0 text-muted-foreground/60",
                  )}
                >
                  {label ? t(label) : segment}
                </span>
              )}
            </React.Fragment>
          );
        })}
      </nav>

      <div className="flex shrink-0 items-center gap-3">
        {clock && (
          <span className="hidden font-mono text-[12px] tabular-nums text-muted-foreground/70 sm:inline">
            {clock}
          </span>
        )}
        <div
          className={cn(
            "flex items-center gap-2 rounded-full border px-3 py-1 font-mono text-[12px]",
            state === "online" && "border-success/40 bg-success/10 text-success",
            state === "connecting" && "border-warning/40 bg-warning/10 text-warning",
            state === "offline" && "border-destructive/40 bg-destructive/10 text-destructive"
          )}
        >
          <span
            className={cn(
              "size-1.5 rounded-full",
              state === "online" && "bg-success",
              state === "connecting" && "bg-warning animate-pulse",
              state === "offline" && "bg-destructive"
            )}
          />
          ENGINE {state === "online" ? `v${data?.config_version ?? "?"}` : state.toUpperCase()}
        </div>
      </div>
    </header>
  );
}
