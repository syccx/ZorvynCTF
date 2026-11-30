"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Save } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Paperclip } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  createChallenge,
  uploadAttachment,
  type ChallengeCategory,
  type ChallengeUpsert,
} from "@/lib/zorvyn";
import { ALL_CATEGORIES, CATEGORY_META } from "@/lib/categories";
import { useLang } from "@/lib/i18n";

interface ChallengeWizardProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  competitionId: string;
  onSaved: () => void;
}

export function ChallengeWizard({
  open,
  onOpenChange,
  competitionId,
  onSaved,
}: ChallengeWizardProps) {
  const [title, setTitle] = React.useState("");
  const [category, setCategory] = React.useState<ChallengeCategory>("web");
  const [difficulty, setDifficulty] = React.useState(1);
  const [points, setPoints] = React.useState(100);
  const [description, setDescription] = React.useState("");
  const [envUrl, setEnvUrl] = React.useState("");
  const [goalText, setGoalText] = React.useState("");
  const [hint, setHint] = React.useState("");
  const [files, setFiles] = React.useState<File[]>([]);
  const [startPaused, setStartPaused] = React.useState(false);
  const [pinPriority, setPinPriority] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const { t } = useLang();

  React.useEffect(() => {
    if (!open) {
      setTitle("");
      setCategory("web");
      setDifficulty(1);
      setPoints(100);
      setDescription("");
      setEnvUrl("");
      setGoalText("");
      setHint("");
      setFiles([]);
      setStartPaused(false);
      setPinPriority(false);
    }
  }, [open]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!title.trim()) {
      toast.error(t("cw.err.title"));
      return;
    }
    const body: ChallengeUpsert = {
      competition_id: competitionId,
      title: title.trim(),
      category,
      difficulty: Math.min(10, Math.max(0, Number(difficulty) || 0)),
      points: Math.max(0, Number(points) || 0),
      priority: pinPriority ? 1 : 0,
      initial_status: startPaused ? "stopped" : "active",
      description: description.trim(),
      env_url: envUrl.trim(),
      goal_text: goalText.trim(),
      hints: hint.trim() ? [{ content: hint.trim(), creator: "human" }] : undefined,
    };
    setSaving(true);
    try {
      const created = await createChallenge(body);
      // 建题后立即带上附件（走既有上传接口，失败不阻塞建题本身）。
      if (files.length > 0) {
        let uploaded = 0;
        for (const file of files) {
          try {
            await uploadAttachment(created.id, file);
            uploaded += 1;
          } catch (uploadError) {
            toast.error(t("cw.toast.attachmentFailed", { name: file.name }), {
              description:
                uploadError instanceof Error
                  ? uploadError.message
                  : String(uploadError),
            });
          }
        }
        if (uploaded > 0) {
          toast.success(
            t("cw.toast.attachmentsUploaded", { n: uploaded }),
          );
        }
      }
      toast.success(t("cw.toast.created", { title: body.title }), {
        description: t("cw.toast.created.desc"),
      });
      onOpenChange(false);
      onSaved();
    } catch (error) {
      toast.error(t("cw.toast.failed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange} direction="right">
      <DrawerContent className="w-full max-w-md overflow-y-auto p-0">
        <form onSubmit={handleSubmit} className="flex h-full flex-col">
          <DrawerHeader className="px-6 pt-6">
            <DrawerTitle className="font-mono">{t("cw.title")}</DrawerTitle>
            <DrawerDescription>{t("cw.desc")}</DrawerDescription>
          </DrawerHeader>

          <div className="flex-1 space-y-5 overflow-y-auto px-6 pb-6">
            <div className="space-y-2">
              <Label htmlFor="challenge-title">{t("cw.f.title")}</Label>
              <Input
                id="challenge-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder={t("cw.f.title.placeholder")}
                className="font-mono"
                autoFocus
              />
            </div>

            <div className="space-y-2">
              <Label>{t("cw.f.category")}</Label>
              <div className="grid grid-cols-3 gap-2">
                {ALL_CATEGORIES.map((value) => {
                  const meta = CATEGORY_META[value];
                  const Icon = meta.icon;
                  const active = category === value;
                  return (
                    <button
                      key={value}
                      type="button"
                      onClick={() => setCategory(value)}
                      className={cn(
                        "flex items-center justify-center gap-1.5 rounded-lg border px-2 py-2 font-mono text-xs transition-colors",
                        active
                          ? meta.badge
                          : "border-border/60 bg-transparent text-muted-foreground hover:border-border hover:text-foreground",
                      )}
                    >
                      <Icon className="size-3.5" />
                      {t(`cat.${value}`)}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-2">
                <Label htmlFor="challenge-difficulty">{t("cw.f.difficulty")}</Label>
                <Input
                  id="challenge-difficulty"
                  type="number"
                  min={0}
                  max={10}
                  value={difficulty}
                  onChange={(e) => setDifficulty(Number(e.target.value))}
                  className="font-mono"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="challenge-points">{t("cw.f.points")}</Label>
                <Input
                  id="challenge-points"
                  type="number"
                  min={0}
                  value={points}
                  onChange={(e) => setPoints(Number(e.target.value))}
                  className="font-mono"
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="challenge-description">{t("cw.f.description")}</Label>
              <Textarea
                id="challenge-description"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={t("cw.f.description.placeholder")}
                className="min-h-28 font-mono text-xs"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="challenge-env">{t("cw.f.env")}</Label>
              <Input
                id="challenge-env"
                value={envUrl}
                onChange={(e) => setEnvUrl(e.target.value)}
                placeholder={t("cw.f.env.placeholder")}
                className="font-mono text-xs"
              />
              <p className="text-xs text-muted-foreground">{t("cw.f.env.hint")}</p>
            </div>

            <div className="space-y-2">
              <Label htmlFor="challenge-goal">{t("cw.f.goal")}</Label>
              <Textarea
                id="challenge-goal"
                value={goalText}
                onChange={(e) => setGoalText(e.target.value)}
                placeholder={t("cw.f.goal.placeholder")}
                className="min-h-16 font-mono text-xs"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="challenge-hint">{t("cw.f.hint")}</Label>
              <Textarea
                id="challenge-hint"
                value={hint}
                onChange={(e) => setHint(e.target.value)}
                placeholder={t("cw.f.hint.placeholder")}
                className="min-h-16 font-mono text-xs"
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="challenge-attachments">{t("cw.f.attachments")}</Label>
              <label
                htmlFor="challenge-attachments"
                className="flex cursor-pointer items-center gap-2 rounded-lg border border-dashed border-border/70 px-3 py-2.5 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
              >
                <Paperclip className="size-3.5 shrink-0" />
                <span className="truncate font-mono">
                  {files.length > 0
                    ? files.map((f) => f.name).join(", ")
                    : t("cw.f.attachments.pick")}
                </span>
              </label>
              <input
                id="challenge-attachments"
                type="file"
                multiple
                className="hidden"
                onChange={(e) => {
                  setFiles(Array.from(e.target.files ?? []));
                  // 允许重复选择同一批文件（清空 value 让 change 再次触发）
                  e.target.value = "";
                }}
              />
              <p className="text-xs text-muted-foreground">
                {t("cw.f.attachments.hint")}
              </p>
            </div>

            <div className="space-y-2 pt-1">
              <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground select-none">
                <input
                  type="checkbox"
                  checked={startPaused}
                  onChange={(e) => setStartPaused(e.target.checked)}
                  disabled={saving}
                  className="size-3.5 accent-primary"
                />
                <span>{t("cw.startPaused")}</span>
              </label>
              <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground select-none">
                <input
                  type="checkbox"
                  checked={pinPriority}
                  onChange={(e) => setPinPriority(e.target.checked)}
                  disabled={saving}
                  className="size-3.5 accent-primary"
                />
                <span>{t("cw.pinPriority")}</span>
              </label>
            </div>
          </div>

          <DrawerFooter className="px-6 pb-6">
            <div className="flex gap-2">
              <Button
                type="button"
                variant="outline"
                className="flex-1"
                onClick={() => onOpenChange(false)}
                disabled={saving}
              >
                {t("c.cancel")}
              </Button>
              <Button type="submit" className="flex-1" disabled={saving}>
                {saving ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Save className="size-4" />
                )}
                {t("cw.btn.create")}
              </Button>
            </div>
          </DrawerFooter>
        </form>
      </DrawerContent>
    </Drawer>
  );
}
