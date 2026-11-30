"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { BookMarked, Loader2, Pencil, Plus, Save, Trash2, X } from "lucide-react";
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
import { cn } from "@/lib/utils";
import { CATEGORY_META } from "@/lib/categories";
import { useLang, type DictKey } from "@/lib/i18n";
import {
  createTechniqueCard,
  deleteTechniqueCard,
  fetchTechniqueCards,
  updateTechniqueCard,
  type TechniqueCard,
} from "@/lib/zorvyn";

const CARD_CATEGORIES = ["web", "pwn", "crypto", "reverse", "misc", "other"] as const;

const CATEGORY_KEYS: Record<(typeof CARD_CATEGORIES)[number], DictKey> = {
  web: "cat.web",
  pwn: "cat.pwn",
  crypto: "cat.crypto",
  reverse: "cat.reverse",
  misc: "cat.misc",
  other: "cat.other",
};

interface DraftCard {
  id: string | null; // null = 新建
  category: string;
  title: string;
  points: string;
}

const EMPTY_DRAFT: DraftCard = { id: null, category: "web", title: "", points: "" };

export function KnowledgeCard() {
  const [filter, setFilter] = React.useState<string>("all");
  const { data: cards, isLoading, error, mutate } = useSWR(
    ["techniques", filter],
    () => fetchTechniqueCards(filter === "all" ? undefined : filter),
  );
  const [draft, setDraft] = React.useState<DraftCard | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [deletingId, setDeletingId] = React.useState<string | null>(null);
  const { t } = useLang();

  async function handleSave() {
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
      await mutate();
    } catch (err) {
      toast.error(t("kb.toast.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(card: TechniqueCard) {
    setDeletingId(card.id);
    try {
      await deleteTechniqueCard(card.id);
      toast.success(t("kb.toast.deleted"));
      await mutate();
    } catch (err) {
      toast.error(t("kb.toast.deleteFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <Card className="glass-card space-y-4 rounded-xl p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
            <BookMarked className="size-4" /> {t("kb.title")}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">{t("kb.desc")}</p>
        </div>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => setDraft({ ...EMPTY_DRAFT, category: filter === "all" ? "web" : filter })}
        >
          <Plus className="size-3.5" /> {t("kb.add")}
        </Button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        <button
          type="button"
          onClick={() => setFilter("all")}
          className={cn(
            "rounded-full border px-3 py-1 font-mono text-xs transition-colors",
            filter === "all"
              ? "border-primary/60 bg-primary/15 text-primary"
              : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
          )}
        >
          {t("kb.all")}
        </button>
        {CARD_CATEGORIES.map((category) => (
          <button
            key={category}
            type="button"
            onClick={() => setFilter(category)}
            className={cn(
              "rounded-full border px-3 py-1 font-mono text-xs transition-colors",
              filter === category
                ? "border-primary/60 bg-primary/15 text-primary"
                : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
            )}
          >
            {t(CATEGORY_KEYS[category])}
          </button>
        ))}
      </div>

      {isLoading ? (
        <Skeleton className="h-24 rounded-lg" />
      ) : error ? (
        <p className="py-6 text-center font-mono text-xs text-destructive">
          {t("kb.loadFailed")} {String(error.message ?? error)}
        </p>
      ) : !cards || cards.length === 0 ? (
        <p className="py-6 text-center text-xs text-muted-foreground/70">{t("kb.empty")}</p>
      ) : (
        <div className="space-y-2.5">
          {cards.map((card) => {
            const meta = CATEGORY_META[card.category as keyof typeof CATEGORY_META];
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
                  <span className="shrink-0 font-mono text-[11px] text-muted-foreground/70">
                    ×{card.times_used}
                  </span>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-7"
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
                    disabled={deletingId === card.id}
                    onClick={() => handleDelete(card)}
                  >
                    {deletingId === card.id ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Trash2 className="size-3.5 text-muted-foreground" />
                    )}
                  </Button>
                </div>
                <pre className="mt-2 whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-muted-foreground">
                  {card.points}
                </pre>
                <div className="mt-1.5 font-mono text-[11px] text-muted-foreground/60">
                  {card.source_title
                    ? t("kb.source", { title: card.source_title })
                    : t("kb.origin.manual")}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {draft && (
        <div className="space-y-3 rounded-lg border border-primary/30 bg-primary/5 p-4">
          <div className="flex items-center justify-between">
            <Label>{draft.id ? t("kb.edit") : t("kb.add")}</Label>
            <Button type="button" variant="ghost" size="icon" className="size-7" onClick={() => setDraft(null)}>
              <X className="size-3.5" />
            </Button>
          </div>
          <div className="grid gap-3 sm:grid-cols-[160px_1fr]">
            <div className="space-y-1.5">
              <Label className="text-xs">{t("kb.field.category")}</Label>
              <Select value={draft.category} onValueChange={(v) => setDraft({ ...draft, category: v })}>
                <SelectTrigger className="w-full font-mono text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CARD_CATEGORIES.map((category) => (
                    <SelectItem key={category} value={category}>
                      {t(CATEGORY_KEYS[category])}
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
            <textarea
              value={draft.points}
              onChange={(e) => setDraft({ ...draft, points: e.target.value })}
              maxLength={800}
              rows={4}
              className="w-full rounded-md border border-input bg-background px-3 py-2 font-mono text-xs"
              placeholder={t("kb.field.points.placeholder")}
            />
          </div>
          <Button type="button" size="sm" disabled={saving} onClick={handleSave}>
            {saving ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
            {t("kb.save")}
          </Button>
        </div>
      )}
    </Card>
  );
}
