"use client";

import * as React from "react";
import { toast } from "sonner";
import {
  Activity,
  AlertTriangle,
  Loader2,
  Pencil,
  PlugZap,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { cn } from "@/lib/utils";
import {
  deleteWorker,
  resetWorkerCooldown,
  testWorker,
  updateWorker,
  type WorkerConfigOut,
  type WorkerRuntimeStatus,
  type WorkerTestResult,
} from "@/lib/zorvyn";
import { PRESET_LABEL_KEYS, inferPreset } from "@/lib/providers";
import { CATEGORY_META } from "@/lib/categories";
import { useLang, type DictKey } from "@/lib/i18n";

const TASK_TYPE_LABELS: Record<string, string> = {
  bootstrap: "bootstrap",
  reason: "reason",
  explore: "explore",
};

function formatCooldown(seconds: number): string {
  if (seconds >= 60) {
    const mins = Math.ceil(seconds / 60);
    return `${mins}m`;
  }
  return `${Math.max(1, seconds)}s`;
}

interface WorkerCardProps {
  worker: WorkerConfigOut;
  runtime?: WorkerRuntimeStatus;
  onChanged: () => void;
  onEdit: () => void;
}

export function WorkerCard({ worker, runtime, onChanged, onEdit }: WorkerCardProps) {
  const [testing, setTesting] = React.useState(false);
  const [resetting, setResetting] = React.useState(false);
  const [result, setResult] = React.useState<WorkerTestResult | null>(null);
  const [toggling, setToggling] = React.useState(false);
  const [deleteOpen, setDeleteOpen] = React.useState(false);
  const { t } = useLang();

  const preset = inferPreset(worker.type, worker.env);
  const maskedKey = worker.env[preset.apiKeyKey ?? ""];
  const model = worker.env[preset.modelKey ?? ""];

  async function handleTest() {
    setTesting(true);
    setResult(null);
    try {
      const testResult = await testWorker(worker.id);
      setResult(testResult);
      if (testResult.ok) {
        toast.success(t("wc.test.ok", { name: worker.name }), {
          description: `${testResult.latency_ms}ms`,
        });
      } else {
        toast.error(t("wc.test.fail", { name: worker.name }), { description: testResult.detail });
      }
    } catch (error) {
      toast.error(t("wc.test.failed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setTesting(false);
    }
  }

  async function handleToggle(enabled: boolean) {
    setToggling(true);
    try {
      await updateWorker(worker.id, {
        name: worker.name,
        type: worker.type,
        task_types: worker.task_types,
        categories: worker.categories ?? [],
        max_running: worker.max_running,
        priority: worker.priority,
        enabled,
        env: worker.env,
      });
      onChanged();
    } catch (error) {
      toast.error(t("wc.toast.toggled"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setToggling(false);
    }
  }

  async function handleResetCooldown() {
    setResetting(true);
    try {
      await resetWorkerCooldown(worker.id);
      toast.success(t("wk.resetCooldownDone", { name: worker.name }));
      onChanged();
    } catch (error) {
      toast.error(t("wk.resetCooldownFail"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setResetting(false);
    }
  }

  async function handleDelete() {
    try {
      await deleteWorker(worker.id);
      toast.success(t("wc.toast.deleted", { name: worker.name }));
      onChanged();
    } catch (error) {
      toast.error(t("wc.toast.deleteFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    }
  }

  return (
    <Card
      className={cn(
        "glass-card group relative flex flex-col gap-4 rounded-xl p-5 transition-all duration-300 hover:-translate-y-0.5 hover:border-primary/35",
        !worker.enabled && "opacity-60"
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="truncate font-mono text-sm font-semibold">
            {worker.name}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <Badge variant="outline" className="border-border bg-muted/60 font-mono text-[11px] text-muted-foreground">
              {t(PRESET_LABEL_KEYS[preset.id])}
            </Badge>
            {model && (
              <span className="truncate font-mono text-[12px] text-muted-foreground">
                {model}
              </span>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2">
          {toggling ? (
            <Loader2 className="size-4 animate-spin text-muted-foreground" />
          ) : (
            <Switch
              checked={worker.enabled}
              onCheckedChange={handleToggle}
              aria-label={t("wc.toggleAria", { name: worker.name })}
            />
          )}
        </div>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {worker.task_types.map((taskType) => (
          <span
            key={taskType}
            className="rounded-full border border-primary/30 bg-primary/10 px-2 py-0.5 font-mono text-[11px] text-primary/90"
          >
            {TASK_TYPE_LABELS[taskType] ?? taskType}
          </span>
        ))}
        {(worker.categories ?? []).map((category) => (
          <span
            key={category}
            className={cn(
              "rounded-full border px-2 py-0.5 font-mono text-[11px]",
              CATEGORY_META[category]?.badge ?? "border-border text-muted-foreground"
            )}
          >
            {t((`cat.${category}`) as DictKey)}
          </span>
        ))}
      </div>

      <div className="text-[12px] leading-relaxed text-muted-foreground">
        <div>
          {t("wk.concurrency", { n: worker.max_running, p: worker.priority })}
          {maskedKey && (
            <span className="ml-2 text-muted-foreground/60">
              key {maskedKey.slice(0, 4)}…
            </span>
          )}
        </div>
        {runtime && worker.enabled && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
            {runtime.running_slots > 0 ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-primary">
                <Loader2 className="size-2.5 animate-spin" />
                {t("wk.runtime.slots", {
                  used: runtime.running_slots,
                  max: runtime.max_running,
                })}
              </span>
            ) : (
              <span className="rounded-full border border-border bg-muted/40 px-2 py-0.5 text-muted-foreground">
                {t("wk.runtime.idle")}
              </span>
            )}
            {runtime.health === "quota_error" && runtime.cooldown_seconds > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-destructive/40 bg-destructive/10 px-2 py-0.5 text-destructive">
                <AlertTriangle className="size-2.5" />
                {t("wk.runtime.quota", { t: formatCooldown(runtime.cooldown_seconds) })}
              </span>
            )}
            {runtime.health === "unhealthy" && runtime.cooldown_seconds > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-amber-400">
                <AlertTriangle className="size-2.5" />
                {t("wk.runtime.unhealthy", { t: formatCooldown(runtime.cooldown_seconds) })}
              </span>
            )}
            {runtime.failure_streak > 0 && (
              <span className="rounded-full border border-amber-500/30 bg-amber-500/5 px-2 py-0.5 text-amber-400/90">
                {t("wk.runtime.streak", { n: runtime.failure_streak })}
              </span>
            )}
            {(runtime.cooldown_seconds > 0 || runtime.failure_streak > 0) && (
              <button
                type="button"
                disabled={resetting}
                onClick={() => void handleResetCooldown()}
                className="inline-flex items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2 py-0.5 text-primary transition-colors hover:bg-primary/20 disabled:opacity-50"
              >
                {resetting ? (
                  <Loader2 className="size-2.5 animate-spin" />
                ) : (
                  <RotateCcw className="size-2.5" />
                )}
                {t("wk.resetCooldown")}
              </button>
            )}
          </div>
        )}
        {runtime && runtime.active_tasks.length > 0 && (
          <div className="mt-1.5 truncate font-mono text-[11px] text-foreground/75">
            {runtime.active_tasks
              .map((task) => `${task.title} (${task.task_type})`)
              .join(" · ")}
          </div>
        )}
        {result && (
          <div
            className={cn(
              "mt-1 flex items-center gap-1",
              result.ok ? "text-success" : "text-destructive"
            )}
          >
            <Activity className="size-3" />
            {result.ok ? `${result.latency_ms}ms` : result.detail.slice(0, 60)}
          </div>
        )}
      </div>

      <div className="mt-auto flex items-center gap-2 border-t border-border/60 pt-3">
        <Button
          variant="outline"
          size="sm"
          onClick={handleTest}
          disabled={testing}
          className="flex-1 font-mono text-xs"
        >
          {testing ? (
            <Loader2 className="size-3.5 animate-spin" />
          ) : (
            <PlugZap className="size-3.5" />
          )}
          {t("wc.btn.test")}
        </Button>
        <Button
          variant="ghost"
          size="icon"
          onClick={onEdit}
          className="size-8"
          aria-label={t("wc.btn.edit")}
        >
          <Pencil className="size-3.5" />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          className="text-muted-foreground hover:text-destructive"
          aria-label={t("wc.btn.delete")}
          onClick={() => setDeleteOpen(true)}
        >
          <Trash2 className="size-3.5" />
        </Button>
      </div>
      <ConfirmDialog
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title={t("wc.btn.delete")}
        description={t("wc.confirmDelete", { name: worker.name })}
        confirmLabel={t("wc.btn.delete")}
        destructive
        onConfirm={handleDelete}
      />
    </Card>
  );
}
