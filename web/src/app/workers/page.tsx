"use client";

import * as React from "react";
import useSWR from "swr";
import { Cpu, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  fetchConfig,
  fetchWorkersRuntime,
  type WorkerConfigOut,
  type WorkerRuntimeStatus,
} from "@/lib/zorvyn";
import { WorkerCard } from "@/components/workers/worker-card";
import { WorkerForm } from "@/components/workers/worker-form";
import { useLang } from "@/lib/i18n";

export default function WorkersPage() {
  const { data: config, mutate, error, isLoading } = useSWR("config", fetchConfig);
  const { data: runtimeList, mutate: mutateRuntime } = useSWR(
    "workers-runtime",
    fetchWorkersRuntime,
    { refreshInterval: 5000 },
  );
  const [formOpen, setFormOpen] = React.useState(false);
  const [editing, setEditing] = React.useState<WorkerConfigOut | null>(null);
  const { t } = useLang();

  const workers = config?.workers ?? [];
  const intervalSeconds = config?.runtime.interval ?? 3;
  const runtimeById = React.useMemo(() => {
    const map = new Map<string, WorkerRuntimeStatus>();
    for (const item of runtimeList ?? []) {
      map.set(item.id, item);
    }
    return map;
  }, [runtimeList]);

  function openCreate() {
    setEditing(null);
    setFormOpen(true);
  }

  function openEdit(worker: WorkerConfigOut) {
    setEditing(worker);
    setFormOpen(true);
  }

  return (
    <div className="animate-page-enter mx-auto max-w-6xl">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="font-mono text-lg font-bold">{t("wk.title")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("wk.subtitle", { n: intervalSeconds })}
          </p>
        </div>
        <Button onClick={openCreate}>
          <Plus className="size-4" />
          {t("wk.btn.add")}
        </Button>
      </div>

      <div className="mt-6">
        {isLoading ? (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-52 rounded-xl" />
            ))}
          </div>
        ) : error ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <p className="font-mono text-sm text-destructive">{t("wk.err.server")}</p>
            <p className="mt-2 text-xs text-muted-foreground">
              {t("wk.err.server.hint")}
            </p>
          </div>
        ) : workers.length === 0 ? (
          <div className="glass-card rounded-xl p-10 text-center">
            <Cpu className="mx-auto size-10 text-muted-foreground/40" />
            <p className="mt-4 font-mono text-sm text-muted-foreground">
              {t("wk.empty")}
            </p>
            <p className="mt-1 text-xs text-muted-foreground/70">
              {t("wk.empty.hint")}
            </p>
            <Button onClick={openCreate} variant="outline" className="mt-5">
              <Plus className="size-4" />
              {t("wk.empty.btn")}
            </Button>
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {workers.map((worker) => (
              <WorkerCard
                key={worker.id}
                worker={worker}
                runtime={runtimeById.get(worker.id)}
                onChanged={() => {
                  void mutate();
                  void mutateRuntime();
                }}
                onEdit={() => openEdit(worker)}
              />
            ))}
          </div>
        )}
      </div>

      <WorkerForm
        open={formOpen}
        onOpenChange={setFormOpen}
        worker={editing}
        intervalSeconds={intervalSeconds}
        onSaved={() => mutate()}
      />
    </div>
  );
}
