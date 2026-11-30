"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Radar, Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { useLang } from "@/lib/i18n";
import { kbSearch, type KbHit } from "@/lib/zorvyn";

/** 混合检索台：与比赛中 agent 收到的 {kb_section} 同源（/kb/search 混合检索）。 */
export function KbSearchPanel() {
  const [query, setQuery] = React.useState("");
  const [hits, setHits] = React.useState<KbHit[] | null>(null);
  const [domainGuess, setDomainGuess] = React.useState<string | null>(null);
  const [searching, setSearching] = React.useState(false);
  const [showBlock, setShowBlock] = React.useState(false);
  const [block, setBlock] = React.useState("");
  const { t } = useLang();

  async function handleSearch(e?: React.FormEvent) {
    e?.preventDefault();
    const q = query.trim();
    if (!q || searching) return;
    setSearching(true);
    try {
      const outcome = await kbSearch(q);
      setHits(outcome.results ?? []);
      setDomainGuess(outcome.domain_guess ?? null);
      // 注入块按需取：/kb/hint 与 /kb/search 同一评分核心，block 只在展开时展示
      setBlock("");
      setShowBlock(false);
    } catch (err) {
      toast.error(t("kn.search.loadFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSearching(false);
    }
  }

  async function toggleBlock() {
    if (showBlock) {
      setShowBlock(false);
      return;
    }
    if (!block) {
      const q = query.trim();
      if (!q) return;
      try {
        const { kbHint } = await import("@/lib/zorvyn");
        const hint = await kbHint(q);
        setBlock(hint.block ?? "");
      } catch {
        setBlock("");
      }
    }
    setShowBlock(true);
  }

  return (
    <Card className="glass-card space-y-4 rounded-xl p-6">
      <div>
        <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
          <Radar className="size-4" /> {t("kn.tab.search")}
        </h2>
        <p className="mt-1 text-xs text-muted-foreground">{t("kn.search.hint")}</p>
      </div>

      <form onSubmit={handleSearch} className="flex gap-2">
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t("kn.search.placeholder")}
          className="font-mono text-xs"
        />
        <Button type="submit" size="sm" disabled={searching || !query.trim()}>
          {searching ? <Loader2 className="size-4 animate-spin" /> : <Search className="size-4" />}
          {searching ? t("kn.search.searching") : t("kn.search.button")}
        </Button>
      </form>

      {hits === null ? (
        <p className="py-6 text-center text-xs text-muted-foreground/70">{t("kn.search.empty")}</p>
      ) : hits.length === 0 ? (
        <p className="py-6 text-center text-xs text-muted-foreground/70">{t("kn.search.noHits")}</p>
      ) : (
        <div className="space-y-2">
          {domainGuess && (
            <div className="flex items-center gap-1.5 font-mono text-[11px] text-muted-foreground/70">
              {t("kn.domainGuess")}:
              <Badge variant="outline" className="font-mono text-[11px] text-primary">
                {domainGuess}
              </Badge>
            </div>
          )}
          {hits.map((hit, index) => (
            <div
              key={`${hit.source}-${index}`}
              className="rounded-lg border border-border/70 bg-muted/10 p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Badge
                  variant="outline"
                  className={cn(
                    "font-mono text-[10px] uppercase",
                    hit.kind === "wp" && "border-chart-2/40 text-chart-2",
                    hit.kind === "trap" && "border-warning/40 text-warning",
                  )}
                >
                  {hit.kind}
                </Badge>
                <span className="min-w-0 flex-1 truncate text-sm font-medium">
                  {hit.section ?? hit.file}
                </span>
                <span className="shrink-0 font-mono text-[11px] text-muted-foreground/60">
                  {hit.source}
                </span>
              </div>
              {hit.one_liner && (
                <p className="mt-1 text-xs text-muted-foreground">{hit.one_liner}</p>
              )}
              {hit.snippet && (
                <pre className="mt-1.5 whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-muted-foreground">
                  {hit.snippet}
                </pre>
              )}
            </div>
          ))}
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="font-mono text-xs"
            onClick={toggleBlock}
          >
            {showBlock ? t("kn.search.hideBlock") : t("kn.search.showBlock")}
          </Button>
          {showBlock && (
            <pre className="whitespace-pre-wrap break-words rounded-lg border border-primary/25 bg-primary/5 p-3 font-mono text-[12px] leading-relaxed text-muted-foreground">
              {block || "—"}
            </pre>
          )}
        </div>
      )}
    </Card>
  );
}
