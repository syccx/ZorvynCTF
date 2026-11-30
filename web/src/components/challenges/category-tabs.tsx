"use client";

import { cn } from "@/lib/utils";
import { ALL_CATEGORIES, CATEGORY_META } from "@/lib/categories";
import type { ChallengeCategory } from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

export type CategoryTabValue = ChallengeCategory | "all";

interface CategoryTabsProps {
  value: CategoryTabValue;
  /** 每个 Tab 的题目数（含 "all"）。 */
  counts: Partial<Record<CategoryTabValue, number>>;
  onChange: (value: CategoryTabValue) => void;
}

/** CTF 方向分段选择：全部 + 各分类，带计数徽标。 */
export function CategoryTabs({ value, counts, onChange }: CategoryTabsProps) {
  const { t } = useLang();
  const tabs: CategoryTabValue[] = ["all", ...ALL_CATEGORIES];

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {tabs.map((tab) => {
        const active = tab === value;
        const meta = tab === "all" ? null : CATEGORY_META[tab];
        const Icon = meta?.icon;
        const count = counts[tab] ?? 0;
        return (
          <button
            key={tab}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(tab)}
            className={cn(
              "flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 font-mono text-xs transition-colors",
              active
                ? "border-primary/50 bg-primary/15 text-primary"
                : "border-border/60 bg-background text-muted-foreground hover:bg-muted/60 hover:text-foreground",
            )}
          >
            {Icon && <Icon className="size-3.5" />}
            {tab === "all" ? t("ch.tab.all") : t(`cat.${tab}`)}
            <span
              className={cn(
                "rounded-full px-1.5 py-px text-[10px] tabular-nums",
                active ? "bg-primary/20 text-primary" : "bg-muted/70",
              )}
            >
              {count}
            </span>
          </button>
        );
      })}
    </div>
  );
}
