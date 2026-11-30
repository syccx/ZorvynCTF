"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import useSWR from "swr";
import {
  Activity,
  BookOpen,
  Cpu,
  Search,
  Settings,
  Target,
  Terminal,
  Trophy,
} from "lucide-react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { LiveProcessSheet } from "@/components/live-process";
import { fetchChallenges, fetchCompetitions } from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";
import { cn } from "@/lib/utils";

interface PaletteItem {
  id: string;
  group: "pages" | "competitions" | "challenges";
  label: string;
  subtitle?: string;
  href: string;
  projectId?: string | null;
  icon: React.ComponentType<{ className?: string }>;
}

export function CommandPalette() {
  const { t } = useLang();
  const router = useRouter();
  const [open, setOpen] = React.useState(false);
  const [query, setQuery] = React.useState("");
  const [activeIndex, setActiveIndex] = React.useState(0);
  const [liveTarget, setLiveTarget] = React.useState<{
    projectId: string;
    title: string;
  } | null>(null);

  const { data: challenges } = useSWR(
    open ? "palette-challenges" : null,
    () => fetchChallenges(),
    { revalidateOnFocus: false },
  );
  const { data: competitions } = useSWR(
    open ? "palette-competitions" : null,
    fetchCompetitions,
    { revalidateOnFocus: false },
  );

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setOpen((prev) => !prev);
      }
    };
    const onCustomOpen = () => setOpen(true);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("zorvyn:open-palette", onCustomOpen);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("zorvyn:open-palette", onCustomOpen);
    };
  }, []);

  React.useEffect(() => {
    if (!open) {
      setQuery("");
      setActiveIndex(0);
    }
  }, [open]);

  const items = React.useMemo<PaletteItem[]>(() => {
    const base: PaletteItem[] = [
      { id: "page-dashboard", group: "pages", label: t("nav.dashboard"), href: "/dashboard", icon: Activity },
      { id: "page-challenges", group: "pages", label: t("nav.challenges"), href: "/challenges", icon: Target },
      { id: "page-knowledge", group: "pages", label: t("nav.knowledge"), href: "/knowledge", icon: BookOpen },
      { id: "page-workers", group: "pages", label: t("nav.workers"), href: "/workers", icon: Cpu },
      { id: "page-settings", group: "pages", label: t("nav.settings"), href: "/settings", icon: Settings },
    ];
    for (const comp of competitions ?? []) {
      base.push({
        id: `comp-${comp.id}`,
        group: "competitions",
        label: comp.name,
        subtitle: `${comp.solved_count}/${comp.challenge_count}${comp.flag_prefix ? ` · ${comp.flag_prefix}` : ""}`,
        href: `/challenges?comp=${comp.id}`,
        icon: Trophy,
      });
    }
    for (const ch of challenges ?? []) {
      base.push({
        id: `ch-${ch.id}`,
        group: "challenges",
        label: ch.title,
        subtitle: `${ch.category.toUpperCase()} · ${ch.status}${ch.env_url ? ` · ${ch.env_url}` : ""}`,
        href: `/challenges/${ch.id}`,
        projectId: ch.project_id,
        icon: Target,
      });
    }
    const q = query.trim().toLowerCase();
    if (!q) return base.slice(0, 18);
    return base
      .filter((item) => `${item.label} ${item.subtitle ?? ""}`.toLowerCase().includes(q))
      .slice(0, 20);
  }, [challenges, competitions, query, t]);

  React.useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  function activate(item: PaletteItem) {
    setOpen(false);
    router.push(item.href);
  }

  return (
    <>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="overflow-hidden p-0 sm:max-w-lg">
          <DialogHeader className="sr-only">
            <DialogTitle>{t("cmd.trigger")}</DialogTitle>
          </DialogHeader>
          <div className="flex items-center border-b border-border/60 px-3">
            <Search className="size-4 shrink-0 text-muted-foreground" />
            <Input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "ArrowDown") {
                  event.preventDefault();
                  setActiveIndex((idx) => (items.length ? (idx + 1) % items.length : 0));
                } else if (event.key === "ArrowUp") {
                  event.preventDefault();
                  setActiveIndex((idx) => (items.length ? (idx - 1 + items.length) % items.length : 0));
                } else if (event.key === "Enter" && items[activeIndex]) {
                  event.preventDefault();
                  activate(items[activeIndex]);
                }
              }}
              placeholder={t("cmd.placeholder")}
              autoFocus
              className="h-11 border-0 bg-transparent font-mono text-xs shadow-none focus-visible:ring-0"
            />
          </div>
          <div className="max-h-80 overflow-y-auto p-2">
            {items.length === 0 ? (
              <p className="py-8 text-center font-mono text-xs text-muted-foreground">
                {t("cmd.empty")}
              </p>
            ) : (
              items.map((item, idx) => {
                const Icon = item.icon;
                const active = idx === activeIndex;
                return (
                  <div
                    key={item.id}
                    onMouseEnter={() => setActiveIndex(idx)}
                    className={cn(
                      "flex items-center gap-2 rounded-md px-2.5 py-2 text-xs transition-colors",
                      active ? "bg-primary/15 text-foreground" : "text-muted-foreground hover:bg-muted/40",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => activate(item)}
                      className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                    >
                      <Icon className={cn("size-3.5 shrink-0", active && "text-primary")} />
                      <span className="truncate font-mono font-medium text-foreground">
                        {item.label}
                      </span>
                      {item.subtitle && (
                        <span className="ml-auto truncate font-mono text-[11px] text-muted-foreground/80">
                          {item.subtitle}
                        </span>
                      )}
                    </button>
                    {item.projectId && (
                      <button
                        type="button"
                        title={t("ch.liveBtn")}
                        onClick={() => {
                          setOpen(false);
                          setLiveTarget({ projectId: item.projectId!, title: item.label });
                        }}
                        className="shrink-0 rounded p-1 text-muted-foreground hover:bg-primary/20 hover:text-primary"
                      >
                        <Terminal className="size-3.5" />
                      </button>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </DialogContent>
      </Dialog>

      <LiveProcessSheet
        projectId={liveTarget?.projectId ?? null}
        title={liveTarget?.title}
        open={liveTarget !== null}
        onOpenChange={(next) => {
          if (!next) setLiveTarget(null);
        }}
      />
    </>
  );
}
