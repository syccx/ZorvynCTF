"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BookOpen,
  Cpu,
  Globe,
  LayoutDashboard,
  ScrollText,
  Settings,
  Target,
  TerminalSquare,
} from "lucide-react";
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
      { href: "/traffic", labelKey: "nav.traffic", icon: Globe },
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
      if (window.localStorage.getItem("cairn-sidebar-collapsed") === "1") {
        setCollapsed(true);
      }
    } catch {
      // ignore storage errors
    }
    const onToggle = () => {
      setCollapsed((prev) => {
        const next = !prev;
        try {
          window.localStorage.setItem("cairn-sidebar-collapsed", next ? "1" : "0");
        } catch {
          // ignore
        }
        return next;
      });
    };
    window.addEventListener("cairn:toggle-sidebar", onToggle);
    return () => window.removeEventListener("cairn:toggle-sidebar", onToggle);
  }, []);

  return (
    <aside
      className={cn(
        "hidden shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 md:flex",
        collapsed ? "w-15" : "w-56",
      )}
    >
      <div className={cn("flex h-12 items-center gap-2.5 border-b border-sidebar-border px-4", collapsed && "justify-center px-0")}>
        <div className="flex size-7 shrink-0 items-center justify-center rounded-md bg-violet-500/15 text-violet-400 ring-1 ring-violet-500/30">
          <TerminalSquare className="size-4" />
        </div>
        {!collapsed && (
          <span className="font-mono text-sm font-semibold tracking-wider text-foreground">
            ZORVYN
          </span>
        )}
      </div>

      <nav className="flex flex-1 flex-col gap-4 overflow-y-auto px-2.5 py-3">
        {NAV_GROUPS.map((group) => (
          <div key={group.eyebrowKey}>
            {!collapsed && (
              <div className="px-2.5 pb-1.5 text-[11px] font-medium text-muted-foreground/60">
                {t(group.eyebrowKey)}
              </div>
            )}
            <div className="flex flex-col gap-0.5">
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
                      "group flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[13px] transition-colors",
                      collapsed && "justify-center px-0",
                      active
                        ? "bg-white/[0.08] font-medium text-foreground"
                        : "text-sidebar-foreground/70 hover:bg-white/[0.04] hover:text-foreground",
                    )}
                  >
                    <Icon
                      className={cn(
                        "size-4 shrink-0 transition-colors",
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
          <div className="flex size-6 shrink-0 items-center justify-center rounded-full bg-white/[0.08] font-mono text-[11px] font-semibold text-foreground">
            Z
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="truncate text-xs font-medium text-foreground/90">Zorvyn CTF</div>
              <div className="truncate text-[10px] text-muted-foreground/60">{t("shell.subtitle")}</div>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
