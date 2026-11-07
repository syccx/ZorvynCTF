"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BookOpen, Cpu, LayoutDashboard, Settings, Target, TerminalSquare } from "lucide-react";
import { cn } from "@/lib/utils";
import { useLang, type DictKey } from "@/lib/i18n";

const NAV_GROUPS: {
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
      { href: "/settings", labelKey: "nav.settings", icon: Settings },
    ],
  },
];

export function Sidebar() {
  const pathname = usePathname();
  const { t } = useLang();

  return (
    <aside className="hidden w-56 shrink-0 flex-col border-r border-sidebar-border bg-sidebar md:flex">
      <div className="flex items-center gap-3 px-5 py-5">
        <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-primary/30 bg-primary/10">
          <TerminalSquare className="size-5 text-primary" />
        </div>
        <div className="leading-tight">
          <div className="font-mono text-sm font-bold tracking-wider">
            CAIRN<span className="text-primary">{"//"}</span>CTF
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">
            {t("shell.subtitle")}
          </div>
        </div>
      </div>

      <div className="cyber-divider mx-4" />

      <nav className="mt-2 flex flex-1 flex-col px-3">
        {NAV_GROUPS.map((group) => (
          <div key={group.eyebrowKey}>
            <div className="px-3 pb-1.5 pt-5 font-mono text-[11px] uppercase tracking-[0.14em] text-muted-foreground/60">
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
                    className={cn(
                      "group flex items-center gap-3 rounded-md px-3 py-2 font-mono text-[13px] transition-colors",
                      active
                        ? "nav-active-bar bg-primary/10 text-primary"
                        : "text-sidebar-foreground/70 hover:bg-sidebar-accent/60 hover:text-sidebar-foreground",
                    )}
                  >
                    <Icon
                      className={cn(
                        "size-4 shrink-0 transition-colors",
                        active ? "text-primary" : "text-muted-foreground group-hover:text-foreground",
                      )}
                    />
                    {t(item.labelKey)}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="cyber-divider mx-4 opacity-60" />
      {/* 单行小字版权栏：「纯本地运行」收进悬停提示，避免堆一坨微型文字。 */}
      <div className="px-5 py-4">
        <p
          className="font-mono text-[10.5px] leading-relaxed text-muted-foreground/50"
          title={t("shell.localOnly")}
        >
          {t("shell.fork")}
        </p>
      </div>
    </aside>
  );
}
