"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Save, Trophy } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  createCompetition,
  updateCompetition,
  type CompetitionSummary,
} from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";

interface CompetitionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  competition?: CompetitionSummary | null;
  onCreated?: (competitionId: string) => void;
  onSaved?: () => void;
}

export function CompetitionDialog({
  open,
  onOpenChange,
  competition,
  onCreated,
  onSaved,
}: CompetitionDialogProps) {
  const isEdit = Boolean(competition);
  const [name, setName] = React.useState("");
  const [notes, setNotes] = React.useState("");
  const [flagPrefix, setFlagPrefix] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const { t } = useLang();

  React.useEffect(() => {
    if (!open) {
      setName("");
      setNotes("");
      setFlagPrefix("");
      return;
    }
    if (competition) {
      setName(competition.name);
      setNotes(competition.notes ?? "");
      setFlagPrefix(competition.flag_prefix ?? "");
    }
  }, [open, competition]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      toast.error(t("cmp.err.name"));
      return;
    }
    setSaving(true);
    try {
      if (competition) {
        const updated = await updateCompetition(competition.id, {
          name: name.trim(),
          notes: notes.trim(),
          flag_prefix: flagPrefix.trim(),
        });
        toast.success(t("cmp.toast.updated", { name: updated.name }));
        onOpenChange(false);
        onSaved?.();
      } else {
        const created = await createCompetition({
          name: name.trim(),
          notes: notes.trim(),
          flag_prefix: flagPrefix.trim(),
        });
        toast.success(t("cmp.toast.created", { name: created.name }));
        onOpenChange(false);
        onCreated?.(created.id);
        onSaved?.();
      }
    } catch (error) {
      toast.error(t("cmp.toast.failed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm" onClick={(e) => e.stopPropagation()}>
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle className="font-mono">
              {isEdit ? t("cmp.editTitle") : t("cmp.title")}
            </DialogTitle>
            <DialogDescription>{t("cmp.desc")}</DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-4">
            <div className="space-y-2">
              <Label htmlFor="competition-name">{t("cmp.name")}</Label>
              <Input
                id="competition-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t("cmp.name.placeholder")}
                className="font-mono"
                autoFocus
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="competition-flag-prefix">{t("cmp.flagPrefix")}</Label>
              <Input
                id="competition-flag-prefix"
                value={flagPrefix}
                onChange={(e) => setFlagPrefix(e.target.value)}
                placeholder={t("cmp.flagPrefix.placeholder")}
                className="font-mono text-xs"
              />
              <p className="text-[11px] text-muted-foreground">{t("cmp.flagPrefix.hint")}</p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="competition-notes">{t("cmp.notes")}</Label>
              <Textarea
                id="competition-notes"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder={t("cmp.notes.placeholder")}
                className="min-h-16 text-xs"
              />
            </div>
          </div>
          <DialogFooter>
            <Button type="submit" disabled={saving} className="w-full">
              {saving ? (
                <Loader2 className="size-4 animate-spin" />
              ) : isEdit ? (
                <Save className="size-4" />
              ) : (
                <Trophy className="size-4" />
              )}
              {isEdit ? t("cmp.btn.save") : t("cmp.btn.create")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
