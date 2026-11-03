"use client";

import * as React from "react";
import { toast } from "sonner";
import {
  Activity,
  Loader2,
  Pencil,
  PlugZap,
  Trash2,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import {
  deleteWorker,
  testWorker,
  updateWorker,
  type WorkerConfigOut,
  type WorkerTestResult,
} from "@/lib/cairn";
import { PRESET_LABEL_KEYS, inferPreset } from "@/lib/providers";
import { CATEGORY_META } from "@/lib/categories";
import { useLang, type DictKey } from "@/lib/i18n";

const TASK_TYPE_LABELS: Record<string, string> = {
  bootstrap: "bootstrap",
  reason: "reason",
  explore: "explore",
};

interface WorkerCardProps {
  worker: WorkerConfigOut;
  onChanged: () => void;
  onEdit: () => void;
}

export function WorkerCard({ worker, onChanged, onEdit }: WorkerCardProps) {
  const [testing, setTesting] = React.useState(false);
  const [result, setResult] = React.useState<WorkerTestResult | null>(null);
  const [toggling, setToggling] = React.useState(false);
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
          onClick={() => {
            toast(t("wc.confirmDelete", { name: worker.name }), {
              action: { label: t("wc.btn.delete"), onClick: handleDelete },
            });
          }}
        >
          <Trash2 className="size-3.5" />
        </Button>
      </div>
    </Card>
  );
}
