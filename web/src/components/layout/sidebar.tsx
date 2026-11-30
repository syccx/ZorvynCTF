"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BookOpen,
  Cpu,
  LayoutDashboard,
  ScrollText,
  Settings,
  Target,
} from "lucide-react";
import { ZorvynLogo } from "@/components/brand/zorvyn-logo";
import { cn } from "@/lib/utils";
import { useLang, type DictKey } from "@/lib/i18n";

export const NAV_GROUPS: {
  eyebrowKey: DictKey;
  items: { href: string; labelKey: DictKey; icon: typeof Cpu }[];
}[] = [
  {
    eyebrowKey: "nav.group.ops",
    items: [
      { href: "/dashboard", labelKey: "nav.dashboard", icon: LayoutDashboard },
      { href: "/challenges", labelKey: "nav.challenges", icon: Target },
      { href: "/knowledge", labelKey: "nav.knowledge", icon: BookOpen },
    ],
  },
  {
    eyebrowKey: "nav.group.system",
    items: [
      { href: "/workers", labelKey: "nav.workers", icon: Cpu },
      { href: "/logs", labelKey: "nav.logs", icon: ScrollText },
      { href: "/settings", labelKey: "nav.settings", icon: Settings },
    ],
  },
];

export function Sidebar() {
  const pathname = usePathname();
  const { t } = useLang();
  const [collapsed, setCollapsed] = React.useState(false);

  React.useEffect(() => {
    try {
      if (window.localStorage.getItem("zorvyn-sidebar-collapsed") === "1") {
        setCollapsed(true);
      }
    } catch {
      // ignore storage errors
    }
    const onToggle = () => {
      setCollapsed((prev) => {
        const next = !prev;
        try {
          window.localStorage.setItem("zorvyn-sidebar-collapsed", next ? "1" : "0");
        } catch {
          // ignore
        }
        return next;
      });
    };
    window.addEventListener("zorvyn:toggle-sidebar", onToggle);
    return () => window.removeEventListener("zorvyn:toggle-sidebar", onToggle);
  }, []);

  return (
    <aside
      className={cn(
        "sticky top-0 hidden h-screen shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 md:flex",
        collapsed ? "w-16" : "w-60",
      )}
    >
      <Link
        href="/dashboard"
        className={cn(
          "gem-cover group relative flex h-16 shrink-0 items-center gap-3.5 overflow-hidden border-b border-sidebar-border px-4 transition-colors",
          collapsed && "justify-center px-0",
        )}
      >
        <div
          aria-hidden
          className="gem-facet-sheen pointer-events-none absolute inset-0 opacity-60 transition-opacity duration-300 group-hover:opacity-100"
        />
        <div className="relative flex size-10 shrink-0 items-center justify-center rounded-xl border border-violet-500/25 bg-violet-500/10 shadow-sm ring-1 ring-inset ring-white/20 transition-transform duration-200 group-hover:scale-[1.03] dark:border-violet-400/30 dark:bg-violet-500/15 dark:ring-white/10">
          <ZorvynLogo className="size-6" />
        </div>
        {!collapsed && (
          <div className="relative min-w-0 leading-none">
            <span className="block font-mono text-[20px] font-extrabold tracking-[0.06em] text-foreground">
              Zorvyn
            </span>
            <span className="mt-1 block font-mono text-[10px] font-medium tracking-[0.2em] text-muted-foreground/75">
              CTF WORKBENCH
            </span>
          </div>
        )}
      </Link>

      <nav className="flex flex-1 flex-col gap-5 overflow-y-auto px-3 py-4">
        {NAV_GROUPS.map((group) => (
          <div key={group.eyebrowKey}>
            {!collapsed && (
              <div className="px-3 pb-2 text-xs font-medium tracking-wider text-muted-foreground/70">
                {t(group.eyebrowKey)}
              </div>
            )}
            <div className="flex flex-col gap-1">
              {group.items.map((item) => {
                const active =
                  pathname === item.href || pathname.startsWith(`${item.href}/`);
                const Icon = item.icon;
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    title={collapsed ? t(item.labelKey) : undefined}
                    className={cn(
                      "group flex items-center gap-3 rounded-lg px-3 py-2.5 text-[15px] leading-none transition-colors",
                      collapsed && "justify-center px-0",
                      active
                        ? "bg-foreground/[0.08] font-medium text-foreground shadow-[inset_0_0_0_1px_rgba(0,0,0,0.06)] dark:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]"
                        : "text-sidebar-foreground/80 hover:bg-foreground/[0.05] hover:text-foreground",
                    )}
                  >
                    <Icon
                      className={cn(
                        "size-[18px] shrink-0 transition-colors",
                        active ? "text-foreground" : "text-muted-foreground group-hover:text-foreground",
                      )}
                    />
                    {!collapsed && <span className="truncate">{t(item.labelKey)}</span>}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className={cn("border-t border-sidebar-border p-3", collapsed && "flex justify-center px-0")}>
        <div className="flex items-center gap-2.5 px-1.5 py-1">
          <div className="flex size-7 shrink-0 items-center justify-center rounded-full bg-foreground/[0.08] font-mono text-xs font-semibold text-foreground">
            Z
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="truncate text-[13px] font-medium text-foreground/90">Zorvyn CTF</div>
              <div className="truncate text-[11px] text-muted-foreground/70">{t("shell.subtitle")}</div>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
