"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Trophy } from "lucide-react";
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
import { createCompetition } from "@/lib/cairn";
import { useLang } from "@/lib/i18n";

interface CompetitionDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (competitionId: string) => void;
}

export function CompetitionDialog({
  open,
  onOpenChange,
  onCreated,
}: CompetitionDialogProps) {
  const [name, setName] = React.useState("");
  const [notes, setNotes] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const { t } = useLang();

  React.useEffect(() => {
    if (!open) {
      setName("");
      setNotes("");
    }
  }, [open]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      toast.error(t("cmp.err.name"));
      return;
    }
    setSaving(true);
    try {
      const competition = await createCompetition({
        name: name.trim(),
        notes: notes.trim(),
      });
      toast.success(t("cmp.toast.created", { name: competition.name }));
      onOpenChange(false);
      onCreated(competition.id);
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
      <DialogContent className="max-w-sm">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle className="font-mono">{t("cmp.title")}</DialogTitle>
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
              ) : (
                <Trophy className="size-4" />
              )}
              {t("cmp.btn.create")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
