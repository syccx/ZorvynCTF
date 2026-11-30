"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import {
  BookMarked,
  BookOpen,
  Database,
  FlaskConical,
  History,
  Loader2,
  Pencil,
  Plus,
  Save,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { ALL_CATEGORIES, CATEGORY_META } from "@/lib/categories";
import { useLang, type DictKey } from "@/lib/i18n";
import {
  createTechniqueCard,
  deleteTechniqueCard,
  fetchEvents,
  fetchKbStats,
  fetchTechniqueCards,
  updateTechniqueCard,
  type TechniqueCard,
} from "@/lib/zorvyn";
import { KbSearchPanel } from "@/components/knowledge/kb-search-panel";
import { PayloadLookup } from "@/components/knowledge/payload-lookup";

interface DraftCard {
  id: string | null;
  category: string;
  title: string;
  points: string;
}

const EMPTY_DRAFT: DraftCard = { id: null, category: "web", title: "", points: "" };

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
  const { data: cards, isLoading, mutate: mutateCards } = useSWR("techniques-all", () =>
    fetchTechniqueCards(),
  );
  const { data: kbStats } = useSWR("kb-stats", fetchKbStats);
  const { data: mergedEvents } = useSWR("kb-merged-events", () =>
    fetchEvents({ include_kind: "technique.distill_merged", limit: 30 }),
  );

  const [kbTab, setKbTab] = React.useState<"cards" | "search" | "payload">("cards");
  const [cardQuery, setCardQuery] = React.useState("");
  const [cardCategory, setCardCategory] = React.useState<string>("all");
  const [draft, setDraft] = React.useState<DraftCard | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [deletingId, setDeletingId] = React.useState<string | null>(null);

  async function handleSaveCard() {
    if (!draft || !draft.title.trim() || !draft.points.trim()) {
      toast.error(t("kb.err.required"));
      return;
    }
    setSaving(true);
    try {
      const body = {
        category: draft.category,
        title: draft.title.trim(),
        points: draft.points.trim(),
      };
      if (draft.id) {
        await updateTechniqueCard(draft.id, body);
      } else {
        await createTechniqueCard(body);
      }
      toast.success(t("kb.toast.saved"));
      setDraft(null);
      await mutateCards();
    } catch (err) {
      toast.error(t("kb.toast.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteCard(card: TechniqueCard) {
    setDeletingId(card.id);
    try {
      await deleteTechniqueCard(card.id);
      toast.success(t("kb.toast.deleted"));
      await mutateCards();
    } catch (err) {
      toast.error(t("kb.toast.deleteFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setDeletingId(null);
    }
  }

  const total = cards?.length ?? 0;
  const kbCount = cards?.filter((c) => c.origin === "kb_import").length ?? 0;
  const llmCount = cards?.filter((c) => c.origin === "llm").length ?? 0;
  const wpCount = kbStats?.wp_count ?? 0;
  const filteredCards = React.useMemo(() => {
    const q = cardQuery.trim().toLowerCase();
    return (cards ?? []).filter((card) => {
      if (cardCategory !== "all" && card.category !== cardCategory) return false;
      if (!q) return true;
      return (
        card.title.toLowerCase().includes(q) ||
        card.points.toLowerCase().includes(q) ||
        card.category.toLowerCase().includes(q)
      );
    });
  }, [cards, cardCategory, cardQuery]);

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <div className="flex items-center gap-3">
        <div className="flex size-10 items-center justify-center rounded-lg border border-primary/30 bg-primary/10">
          <BookOpen className="size-5 text-primary" />
        </div>
        <div>
          <h1 className="font-mono text-lg font-bold">{t("kn.title")}</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {t("kn.subtitle", { cards: total, wps: wpCount })}
          </p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-3">
          <div className="hidden items-center gap-4 font-mono text-xs text-muted-foreground sm:flex">
            <span className="flex items-center gap-1.5">
              <Database className="size-3.5" /> KB {kbCount}
            </span>
            <span className="flex items-center gap-1.5">
              <FlaskConical className="size-3.5" /> {t("kn.stat.distilled", { n: llmCount })}
            </span>
          </div>
          <div className="inline-flex rounded-lg border border-border bg-muted/40 p-1">
            {(
              [
                ["cards", `技法卡 (${total})`],
                ["search", "检索台"],
                ["payload", "Payload 速查"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setKbTab(key)}
                className={cn(
                  "rounded-md px-3 py-1.5 text-xs font-medium transition-colors",
                  kbTab === key
                    ? "bg-white/[0.1] text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {kbTab === "search" && (
        <div className="mt-6">
          <KbSearchPanel />
        </div>
      )}

      {kbTab === "payload" && (
        <div className="mt-6">
          <PayloadLookup />
        </div>
      )}

      <Card className={cn("glass-card mt-6 space-y-4 rounded-xl p-6", kbTab !== "cards" && "hidden")}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
              <BookMarked className="size-4" /> {t("kn.tab.cards")}
              {cards && (
                <span className="font-mono text-xs font-normal text-muted-foreground">
                  {t("kn.cards.count", { n: filteredCards.length })}
                </span>
              )}
            </h2>
            <p className="mt-1 text-xs text-muted-foreground">{t("kb.manage.desc")}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              className="h-8 font-mono text-xs"
              onClick={() =>
                setDraft({
                  ...EMPTY_DRAFT,
                  category: cardCategory === "all" ? "web" : cardCategory,
                })
              }
            >
              <Plus className="size-3.5" /> {t("kb.add")}
            </Button>
            <div className="relative w-48 sm:w-56">
              <Search className="pointer-events-none absolute left-2.5 top-2 size-3.5 text-muted-foreground" />
              <Input
                value={cardQuery}
                onChange={(e) => setCardQuery(e.target.value)}
                placeholder={t("kb.field.title.placeholder")}
                className="h-8 pl-8 font-mono text-xs"
              />
            </div>
            <div className="flex flex-wrap items-center gap-1">
              {(["all", ...ALL_CATEGORIES] as const).map((cat) => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setCardCategory(cat)}
                  className={cn(
                    "rounded-md border px-2 py-1 font-mono text-[11px] uppercase transition-colors",
                    cardCategory === cat
                      ? "border-primary/60 bg-primary/15 text-primary"
                      : "border-border/50 text-muted-foreground hover:text-foreground",
                  )}
                >
                  {cat}
                </button>
              ))}
            </div>
          </div>
        </div>

        {draft && (
          <div className="space-y-3 rounded-lg border border-primary/30 bg-primary/5 p-4">
            <div className="flex items-center justify-between">
              <Label>{draft.id ? t("kb.edit") : t("kb.add")}</Label>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-7"
                onClick={() => setDraft(null)}
              >
                <X className="size-3.5" />
              </Button>
            </div>
            <div className="grid gap-3 sm:grid-cols-[160px_1fr]">
              <div className="space-y-1.5">
                <Label className="text-xs">{t("kb.field.category")}</Label>
                <Select
                  value={draft.category}
                  onValueChange={(v) => setDraft({ ...draft, category: v })}
                >
                  <SelectTrigger className="w-full font-mono text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {ALL_CATEGORIES.map((category) => (
                      <SelectItem key={category} value={category}>
                        {t(`cat.${category}` as DictKey)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label className="text-xs">{t("kb.field.title")}</Label>
                <Input
                  value={draft.title}
                  onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                  maxLength={60}
                  className="font-mono text-xs"
                  placeholder={t("kb.field.title.placeholder")}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs">{t("kb.field.points")}</Label>
              <Textarea
                value={draft.points}
                onChange={(e) => setDraft({ ...draft, points: e.target.value })}
                maxLength={800}
                rows={4}
                className="font-mono text-xs"
                placeholder={t("kb.field.points.placeholder")}
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setDraft(null)}
              >
                {t("c.cancel")}
              </Button>
              <Button
                type="button"
                size="sm"
                disabled={saving}
                onClick={() => void handleSaveCard()}
              >
                {saving ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Save className="size-3.5" />
                )}
                {t("kb.save")}
              </Button>
            </div>
          </div>
        )}

        {isLoading ? (
          <Skeleton className="h-24 rounded-lg" />
        ) : filteredCards.length === 0 ? (
          <p className="py-6 text-center text-xs text-muted-foreground/70">{t("kb.empty")}</p>
        ) : (
          <div className="space-y-2.5">
            {filteredCards.map((card) => {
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
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="size-7"
                      aria-label={t("kb.edit")}
                      onClick={() =>
                        setDraft({
                          id: card.id,
                          category: card.category,
                          title: card.title,
                          points: card.points,
                        })
                      }
                    >
                      <Pencil className="size-3.5 text-muted-foreground" />
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="size-7"
                      aria-label={t("c.delete")}
                      disabled={deletingId === card.id}
                      onClick={() => void handleDeleteCard(card)}
                    >
                      {deletingId === card.id ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <Trash2 className="size-3.5 text-muted-foreground hover:text-destructive" />
                      )}
                    </Button>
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
