"use client";

import * as React from "react";
import useSWR from "swr";
import { BookMarked, BookOpen, Database, FlaskConical, History } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { CATEGORY_META } from "@/lib/categories";
import { useLang } from "@/lib/i18n";
import {
  fetchEvents,
  fetchTechniqueCards,
  type TechniqueCard,
} from "@/lib/cairn";
import { KbSearchPanel } from "@/components/knowledge/kb-search-panel";
import { PayloadLookup } from "@/components/knowledge/payload-lookup";

/** 把 points 拆成正文与实战佐证行（蒸馏去重并进来的，渲染时区分样式）。 */
function splitEvidence(points: string): { body: string; evidence: string[] } {
  const body: string[] = [];
  const evidence: string[] = [];
  for (const line of points.split("\n")) {
    if (line.includes("实战佐证")) evidence.push(line);
    else body.push(line);
  }
  return { body: body.join("\n"), evidence };
}

function OriginBadge({ card }: { card: TechniqueCard }) {
  const { t } = useLang();
  if (card.origin === "kb_import") {
    return (
      <Badge variant="outline" className="border-primary/40 bg-primary/10 font-mono text-[10px] text-primary">
        {t("kn.origin.kb_import")}
      </Badge>
    );
  }
  return null;
}

export default function KnowledgePage() {
  const { t } = useLang();
  const { data: cards, isLoading } = useSWR("techniques-all", () =>
    fetchTechniqueCards(),
  );
  const { data: mergedEvents } = useSWR("kb-merged-events", () =>
    fetchEvents({ include_kind: "technique.distill_merged", limit: 30 }),
  );

  const total = cards?.length ?? 0;
  const kbCount = cards?.filter((c) => c.origin === "kb_import").length ?? 0;
  const llmCount = cards?.filter((c) => c.origin === "llm").length ?? 0;

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <div className="flex items-center gap-3">
        <div className="flex size-10 items-center justify-center rounded-lg border border-primary/30 bg-primary/10">
          <BookOpen className="size-5 text-primary" />
        </div>
        <div>
          <h1 className="font-mono text-lg font-bold">{t("kn.title")}</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {t("kn.subtitle", { cards: total, wps: 1049 })}
          </p>
        </div>
        <div className="ml-auto hidden items-center gap-4 font-mono text-xs text-muted-foreground sm:flex">
          <span className="flex items-center gap-1.5">
            <Database className="size-3.5" /> KB {kbCount}
          </span>
          <span className="flex items-center gap-1.5">
            <FlaskConical className="size-3.5" /> {t("kn.stat.distilled", { n: llmCount })}
          </span>
        </div>
      </div>

      <div className="mt-6 grid items-start gap-5 xl:grid-cols-2">
        <KbSearchPanel />
        <PayloadLookup />
      </div>

      <Card className="glass-card mt-5 space-y-4 rounded-xl p-6">
        <div>
          <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
            <BookMarked className="size-4" /> {t("kn.tab.cards")}
            {cards && (
              <span className="font-mono text-xs font-normal text-muted-foreground">
                {t("kn.cards.count", { n: total })}
              </span>
            )}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">{t("kn.cards.hint")}</p>
        </div>

        {isLoading ? (
          <Skeleton className="h-24 rounded-lg" />
        ) : !cards || cards.length === 0 ? (
          <p className="py-6 text-center text-xs text-muted-foreground/70">{t("kb.empty")}</p>
        ) : (
          <div className="space-y-2.5">
            {cards.map((card) => {
              const meta = CATEGORY_META[card.category as keyof typeof CATEGORY_META];
              const { body, evidence } = splitEvidence(card.points);
              return (
                <div key={card.id} className="rounded-lg border border-border/70 bg-muted/10 p-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge
                      variant="outline"
                      className={cn("font-mono text-[11px]", meta?.badge ?? "border-border")}
                    >
                      {meta?.label ?? card.category}
                    </Badge>
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">{card.title}</span>
                    <OriginBadge card={card} />
                    <span className="shrink-0 font-mono text-[11px] text-muted-foreground/70">
                      ×{card.times_used}
                    </span>
                  </div>
                  <pre className="mt-2 whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-muted-foreground">
                    {body}
                  </pre>
                  {evidence.length > 0 && (
                    <div className="mt-2 space-y-1 rounded-md border border-success/20 bg-success/5 p-2">
                      {evidence.map((line, index) => (
                        <p
                          key={index}
                          className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-success/80"
                        >
                          {line.trim()}
                        </p>
                      ))}
                    </div>
                  )}
                  <div className="mt-1.5 font-mono text-[11px] text-muted-foreground/60">
                    {card.source_title
                      ? t("kb.source", { title: card.source_title })
                      : card.origin === "kb_import"
                        ? "Des-CTF-Knowledge"
                        : t("kb.origin.manual")}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {mergedEvents && mergedEvents.length > 0 && (
        <Card className="glass-card mt-5 space-y-2.5 rounded-xl p-6">
          <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
            <History className="size-4" /> technique.distill_merged
          </h2>
          {mergedEvents.map((event) => {
            const into = String(event.payload?.into_card ?? "—");
            const score = event.payload?.score;
            return (
              <div
                key={event.id}
                className="flex flex-wrap items-center gap-2 font-mono text-[12px] text-muted-foreground"
              >
                <span className="text-muted-foreground/60">
                  {new Date(event.created_at).toLocaleString()}
                </span>
                <Badge variant="outline" className="font-mono text-[10px]">
                  {into}
                </Badge>
                {typeof score === "number" && (
                  <span className="text-muted-foreground/60">score={score}</span>
                )}
              </div>
            );
          })}
        </Card>
      )}
    </div>
  );
}
