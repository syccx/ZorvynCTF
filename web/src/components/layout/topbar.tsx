"use client";

import * as React from "react";
import Link from "next/link";
import useSWR from "swr";
import { usePathname } from "next/navigation";
import { Lock, Menu, Moon, PanelLeft, Search, Settings, Sun } from "lucide-react";
import { ZorvynLogo } from "@/components/brand/zorvyn-logo";
import { cn } from "@/lib/utils";
import { fetchConfigVersion } from "@/lib/zorvyn";
import { useLang, type DictKey } from "@/lib/i18n";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { NAV_GROUPS } from "@/components/layout/sidebar";

const CRUMB_LABELS: Record<string, DictKey> = {
  dashboard: "nav.dashboard",
  challenges: "nav.challenges",
  knowledge: "nav.knowledge",
  traffic: "nav.traffic",
  workers: "nav.workers",
  logs: "nav.logs",
  settings: "nav.settings",
};

/** 独立叶子时钟组件，每秒刷新不再触发整个 Topbar 重渲染。 */
const LiveClock = React.memo(function LiveClock() {
  const [clock, setClock] = React.useState("");
  React.useEffect(() => {
    const tick = () =>
      setClock(new Date().toLocaleTimeString("zh-CN", { hour12: false }));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, []);
  if (!clock) return null;
  return (
    <span className="hidden font-mono text-[12px] tabular-nums text-muted-foreground/70 sm:inline">
      {clock}
    </span>
  );
});

export function Topbar() {
  const pathname = usePathname();
  const { t } = useLang();
  const [mobileNavOpen, setMobileNavOpen] = React.useState(false);
  const [isDark, setIsDark] = React.useState(true);

  React.useEffect(() => {
    setIsDark(document.documentElement.classList.contains("dark"));
  }, []);

  function toggleTheme() {
    const nextDark = !isDark;
    setIsDark(nextDark);
    document.documentElement.classList.toggle("dark", nextDark);
    try {
      window.localStorage.setItem("zorvyn-theme", nextDark ? "dark" : "light");
    } catch {
      // ignore
    }
  }
  const { data, error, isLoading } = useSWR("config-version", fetchConfigVersion, {
    refreshInterval: 15_000,
  });
  const { data: authInfo } = useSWR(
    "auth-status",
    async () => {
      const res = await fetch("/api/zorvyn/auth/status", { cache: "no-store" });
      if (!res.ok) return null;
      return (await res.json()) as { auth_required: boolean; authenticated: boolean };
    },
    { revalidateOnFocus: false },
  );

  async function handleLock() {
    await fetch("/api/zorvyn/auth/logout", { method: "POST" }).catch(() => {});
    window.location.reload();
  }

  const state = isLoading ? "connecting" : error ? "offline" : "online";
  const segments = pathname.split("/").filter(Boolean);

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-3 border-b border-border bg-background/95 px-4 backdrop-blur-md sm:px-6">
      <div className="flex min-w-0 items-center gap-2">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8 shrink-0 md:hidden"
          aria-label="Toggle navigation"
          onClick={() => setMobileNavOpen(true)}
        >
          <Menu className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="hidden size-7 shrink-0 text-muted-foreground hover:text-foreground md:inline-flex"
          aria-label="Collapse sidebar"
          onClick={() => window.dispatchEvent(new Event("zorvyn:toggle-sidebar"))}
        >
          <PanelLeft className="size-4" />
        </Button>
        <span className="hidden h-4 w-px bg-border md:inline-block" />
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="hidden h-7 gap-2 rounded-md px-2 text-xs text-muted-foreground hover:bg-white/[0.05] hover:text-foreground sm:inline-flex"
          onClick={() => window.dispatchEvent(new Event("zorvyn:open-palette"))}
        >
          <Search className="size-3.5" />
          <span>{t("cmd.trigger")}</span>
          <kbd className="rounded border border-border bg-muted/60 px-1.5 py-0.5 font-mono text-[10px]">
            Ctrl+K
          </kbd>
        </Button>
        <nav className="ml-1 flex min-w-0 items-center gap-1 overflow-hidden text-xs">
          {segments.map((segment, index) => {
            const label = CRUMB_LABELS[segment];
            const last = index === segments.length - 1;
            return (
              <React.Fragment key={index}>
                {index > 0 && <span className="shrink-0 text-muted-foreground/30">/</span>}
                {label && !last ? (
                  <Link
                    href={`/${segments.slice(0, index + 1).join("/")}`}
                    className="shrink-0 text-muted-foreground transition-colors hover:text-foreground"
                  >
                    {t(label)}
                  </Link>
                ) : (
                  <span
                    className={cn(
                      "truncate",
                      last ? "font-medium text-foreground" : "shrink-0 text-muted-foreground",
                    )}
                  >
                    {label ? t(label) : segment}
                  </span>
                )}
              </React.Fragment>
            );
          })}
        </nav>
      </div>

      <div className="flex shrink-0 items-center gap-2.5">
        <LiveClock />
        <div
          className={cn(
            "flex items-center gap-1.5 rounded-md border border-border bg-muted/40 px-2.5 py-1 font-mono text-[11px]",
            state === "online" && "text-muted-foreground",
            state === "connecting" && "text-warning",
            state === "offline" && "border-destructive/40 text-destructive",
          )}
        >
          <span
            className={cn(
              "size-1.5 rounded-full",
              state === "online" && "bg-success",
              state === "connecting" && "bg-warning animate-pulse",
              state === "offline" && "bg-destructive",
            )}
          />
          <span>{state === "online" ? `v${data?.config_version ?? "?"}` : state.toUpperCase()}</span>
        </div>
        <button
          type="button"
          onClick={toggleTheme}
          title={isDark ? "切换到浅色模式（开灯）" : "切换到深色模式（关灯）"}
          className="inline-flex size-7 items-center justify-center rounded-md border border-border bg-muted/30 text-muted-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
        >
          {isDark ? <Sun className="size-3.5" /> : <Moon className="size-3.5" />}
        </button>
        <Link
          href="/settings"
          title={t("nav.settings")}
          className="inline-flex size-7 items-center justify-center rounded-md border border-border bg-muted/30 text-muted-foreground transition-colors hover:bg-muted/70 hover:text-foreground"
        >
          <Settings className="size-3.5" />
        </Link>
        {authInfo?.auth_required && authInfo.authenticated && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
            title={t("auth.logout")}
            onClick={() => void handleLock()}
          >
            <Lock className="size-3.5" />
          </Button>
        )}
      </div>

      <Dialog open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <DialogContent className="max-w-xs p-4 md:hidden">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 font-mono text-sm">
              <span className="flex size-6 items-center justify-center rounded-md bg-violet-500/10 ring-1 ring-violet-500/25 dark:bg-violet-500/15 dark:ring-violet-500/30">
                <ZorvynLogo className="size-4" />
              </span>
              ZORVYN
            </DialogTitle>
          </DialogHeader>
          <nav className="mt-2 flex flex-col gap-3">
            {NAV_GROUPS.map((group) => (
              <div key={group.eyebrowKey}>
                <div className="px-2 pb-1 font-mono text-[11px] uppercase tracking-[0.14em] text-muted-foreground/60">
                  {t(group.eyebrowKey)}
                </div>
                <div className="flex flex-col gap-0.5">
                  {group.items.map((item) => {
                    const active =
                      pathname === item.href || pathname.startsWith(`${item.href}/`);
                    const Icon = item.icon;
                    return (
                      <Link
                        key={item.href}
                        href={item.href}
                        onClick={() => setMobileNavOpen(false)}
                        className={cn(
                          "flex items-center gap-3 rounded-md px-2.5 py-2 font-mono text-[13px] transition-colors",
                          active
                            ? "bg-primary/10 text-primary"
                            : "text-foreground/75 hover:bg-muted/60 hover:text-foreground",
                        )}
                      >
                        <Icon className="size-4 shrink-0" />
                        {t(item.labelKey)}
                      </Link>
                    );
                  })}
                </div>
              </div>
            ))}
          </nav>
        </DialogContent>
      </Dialog>
    </header>
  );
}
