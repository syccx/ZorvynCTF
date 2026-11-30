"use client";

import * as React from "react";
import Link from "next/link";
import useSWR from "swr";
import { toast } from "sonner";
import { ArrowUpRight, BookMarked, Loader2, Plus, RotateCcw, Save, Trash2, DatabaseBackup, Eraser } from "lucide-react";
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
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { useLang, type Lang } from "@/lib/i18n";
import {
  updateConfig,
  fetchConfig,
  fetchMaintenanceStats,
  pruneEvents,
  type AppConfigUpdate,
} from "@/lib/zorvyn";
import { WatchdogCard } from "@/components/settings/watchdog-card";
import { downloadFromApi } from "@/lib/download";

function HotBadge() {
  const { t } = useLang();
  return (
    <Badge variant="outline" className="border-success/40 bg-success/10 font-mono text-[11px] text-success">
      {t("st.hot")}
    </Badge>
  );
}

function RestartBadge() {
  const { t } = useLang();
  return (
    <Badge variant="outline" className="border-warning/40 bg-warning/10 font-mono text-[11px] text-warning">
      {t("st.needsRestart")}
    </Badge>
  );
}

interface NumberFieldProps {
  id: string;
  label: string;
  value: number;
  onChange: (value: number) => void;
  min?: number;
  suffix?: string;
}

function NumberField({ id, label, value, onChange, min = 1, suffix }: NumberFieldProps) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="flex items-center gap-2">
        <Input
          id={id}
          type="number"
          min={min}
          value={value}
          onChange={(e) => onChange(Number(e.target.value) || min)}
          className="font-mono"
        />
        {suffix && <span className="font-mono text-xs text-muted-foreground">{suffix}</span>}
      </div>
    </div>
  );
}


interface EnvEntry {
  id: string;
  key: string;
  value: string;
}

const OOB_ENV_KEYS = new Set([
  "ZORVYN_OOB_HOST",
  "ZORVYN_OOB_HTTP_URL",
  "ZORVYN_OOB_DNS_DOMAIN",
]);

function toEnvEntries(record: Record<string, string>): EnvEntry[] {
  return Object.entries(record)
    .filter(([key]) => !OOB_ENV_KEYS.has(key))
    .map(([key, value], idx) => ({
      id: `env-${idx}-${key}`,
      key,
      value,
    }));
}

export default function SettingsPage() {
  const { data: config, mutate, error, isLoading } = useSWR("config", fetchConfig);
  const [draft, setDraft] = React.useState<AppConfigUpdate | null>(null);
  const [envEntries, setEnvEntries] = React.useState<EnvEntry[]>([]);
  const [oobHost, setOobHost] = React.useState("");
  const [oobHttpUrl, setOobHttpUrl] = React.useState("");
  const [oobDnsDomain, setOobDnsDomain] = React.useState("");
  const nextEnvIdRef = React.useRef(0);
  const [saving, setSaving] = React.useState(false);
  const [backingUp, setBackingUp] = React.useState(false);
  const [pruning, setPruning] = React.useState(false);
  const [keepDays, setKeepDays] = React.useState("7");
  const [section, setSection] = React.useState<"runtime" | "container" | "notify" | "system">("runtime");
  const { lang, setLang, t } = useLang();
  const { data: maintenance, mutate: mutateMaintenance } = useSWR(
    "maintenance",
    fetchMaintenanceStats,
    { refreshInterval: 30000 },
  );

  function formatDbSize(bytes: number): string {
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
    return `${bytes} B`;
  }

  async function handlePrune() {
    setPruning(true);
    try {
      const result = await pruneEvents(Number(keepDays) || 7);
      toast.success(
        result.deleted > 0
          ? t("st.pruned", { n: result.deleted.toLocaleString(), d: result.keep_days })
          : t("st.prunedNone", { d: result.keep_days }),
      );
      mutateMaintenance();
    } catch (error) {
      toast.error(t("st.pruneFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setPruning(false);
    }
  }

  async function downloadBackup() {
    setBackingUp(true);
    try {
      await downloadFromApi("/api/zorvyn/system/backup", `zorvyn-backup-${Date.now()}.db`);
      toast.success(t("st.toast.backedUp"));
    } catch (err) {
      toast.error(t("st.toast.backupFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setBackingUp(false);
    }
  }

  React.useEffect(() => {
    if (config && !draft) {
      setDraft({
        runtime: { ...config.runtime },
        tasks: {
          bootstrap: { ...config.tasks.bootstrap },
          reason: { ...config.tasks.reason },
          explore: { ...config.tasks.explore },
        },
        container: config.container ? { ...config.container, cap_add: [...config.container.cap_add] } : null,
        local: config.local ? { ...config.local } : null,
        common_env: { ...config.common_env },
      });
      setEnvEntries(toEnvEntries(config.common_env));
      setOobHost(config.common_env.ZORVYN_OOB_HOST ?? "");
      setOobHttpUrl(config.common_env.ZORVYN_OOB_HTTP_URL ?? "");
      setOobDnsDomain(config.common_env.ZORVYN_OOB_DNS_DOMAIN ?? "");
    }
  }, [config, draft]);

  if (isLoading) {
    return (
      <div className="mx-auto max-w-4xl space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 rounded-xl" />
        <Skeleton className="h-48 rounded-xl" />
      </div>
    );
  }

  if (error || !config || !draft) {
    return (
      <div className="glass-card mx-auto max-w-4xl rounded-xl p-10 text-center">
        <p className="font-mono text-sm text-destructive">{t("st.err.server")}</p>
        <p className="mt-2 text-xs text-muted-foreground">
          {t("st.err.server.hint")}
        </p>
      </div>
    );
  }

  const setRuntime = (patch: Partial<AppConfigUpdate["runtime"]>) =>
    setDraft((d) => (d ? { ...d, runtime: { ...d.runtime, ...patch } } : d));
  const setTasks = (patch: Partial<AppConfigUpdate["tasks"]>) =>
    setDraft((d) => (d ? { ...d, tasks: { ...d.tasks, ...patch } } : d));

  async function handleSave(event: React.FormEvent) {
    event.preventDefault();
    if (!draft) return;
    const commonEnv: Record<string, string> = {};
    for (const entry of envEntries) {
      const trimmedKey = entry.key.trim();
      if (!trimmedKey) continue;
      if (Object.prototype.hasOwnProperty.call(commonEnv, trimmedKey)) {
        toast.error(t("st.toast.saveFailed"), {
          description: `Duplicate env key: ${trimmedKey}`,
        });
        return;
      }
      commonEnv[trimmedKey] = entry.value;
    }
    if (oobHost.trim()) commonEnv.ZORVYN_OOB_HOST = oobHost.trim();
    if (oobHttpUrl.trim()) commonEnv.ZORVYN_OOB_HTTP_URL = oobHttpUrl.trim();
    if (oobDnsDomain.trim()) commonEnv.ZORVYN_OOB_DNS_DOMAIN = oobDnsDomain.trim();
    setSaving(true);
    try {
      await updateConfig({ ...draft, common_env: commonEnv });
      setDraft((d) => (d ? { ...d, common_env: commonEnv } : d));
      toast.success(t("st.toast.saved"), {
        description: t("st.toast.saved.desc"),
      });
      await mutate();
    } catch (err) {
      toast.error(t("st.toast.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="animate-page-enter mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-mono text-lg font-bold tracking-tight">{t("st.title")}</h1>
          <p className="mt-1 text-xs text-muted-foreground">
            {t("st.versionLine", {
              v: config.config_version,
              time: new Date(config.updated_at).toLocaleString(),
            })}
          </p>
        </div>
        <div className="inline-flex rounded-lg border border-border bg-muted/40 p-1">
          {(
            [
              ["runtime", "调度与超时"],
              ["container", "容器与网络"],
              ["notify", "监控与通知"],
              ["system", "系统与维护"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setSection(key)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                section === key
                  ? "bg-white/[0.1] text-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <form
        onSubmit={handleSave}
        className={section === "runtime" || section === "container" ? "space-y-5" : "hidden"}
      >
        <div className={section === "runtime" ? "grid items-start gap-5 lg:grid-cols-2" : "hidden"}>
        <Card className="glass-card space-y-5 rounded-xl p-6">
          <div className="flex items-center justify-between">
            <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.runtime")}</h2>
            <HotBadge />
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <NumberField
              id="rt-max-workers"
              label={t("st.rt.maxWorkers")}
              value={draft.runtime.max_workers}
              onChange={(v) => setRuntime({ max_workers: v })}
            />
            <NumberField
              id="rt-max-projects"
              label={t("st.rt.maxProjects")}
              value={draft.runtime.max_running_projects}
              onChange={(v) => setRuntime({ max_running_projects: v })}
            />
            <NumberField
              id="rt-max-project-workers"
              label={t("st.rt.maxProjectWorkers")}
              value={draft.runtime.max_project_workers}
              onChange={(v) => setRuntime({ max_project_workers: v })}
            />
            <NumberField
              id="rt-interval"
              label={t("st.rt.interval")}
              value={draft.runtime.interval}
              onChange={(v) => setRuntime({ interval: v })}
              suffix={t("st.unit.seconds")}
            />
            <NumberField
              id="rt-healthcheck-timeout"
              label={t("st.rt.healthcheck")}
              value={draft.runtime.healthcheck_timeout}
              onChange={(v) => setRuntime({ healthcheck_timeout: v })}
              suffix={t("st.unit.seconds")}
            />
            <div className="space-y-2">
              <Label>{t("st.rt.startupHealthcheck")}</Label>
              <Select
                value={draft.runtime.worker_healthcheck}
                onValueChange={(v) =>
                  setRuntime({ worker_healthcheck: v as "startup_only" | "disabled" })
                }
              >
                <SelectTrigger className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="startup_only">{t("st.rt.startupOnly")}</SelectItem>
                  <SelectItem value="disabled">{t("st.rt.disabledOpt")}</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <Separator />
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <Label>{t("st.rt.execution")}</Label>
                <RestartBadge />
              </div>
              <Select
                value={draft.runtime.execution}
                onValueChange={(v) =>
                  setRuntime({ execution: v as "container" | "local" })
                }
              >
                <SelectTrigger className="w-full font-mono">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="container">{t("st.rt.exec.container")}</SelectItem>
                  <SelectItem value="local">{t("st.rt.exec.local")}</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="rt-prompt-group">{t("st.rt.promptGroup")}</Label>
              <Input
                id="rt-prompt-group"
                value={draft.runtime.prompt_group}
                onChange={(e) => setRuntime({ prompt_group: e.target.value })}
                className="font-mono"
              />
            </div>
          </div>
        </Card>

        <Card className="glass-card space-y-5 rounded-xl p-6">
          <div className="flex items-center justify-between">
            <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.timeouts")}</h2>
            <HotBadge />
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <NumberField
              id="task-bootstrap-timeout"
              label={t("st.task.bootstrapTimeout")}
              value={draft.tasks.bootstrap.timeout}
              onChange={(v) => setTasks({ bootstrap: { ...draft.tasks.bootstrap, timeout: v } })}
              suffix={t("st.unit.seconds")}
            />
            <NumberField
              id="task-bootstrap-conclude"
              label={t("st.task.bootstrapConclude")}
              value={draft.tasks.bootstrap.conclude_timeout}
              onChange={(v) =>
                setTasks({ bootstrap: { ...draft.tasks.bootstrap, conclude_timeout: v } })
              }
              suffix={t("st.unit.seconds")}
            />
            <NumberField
              id="task-reason-timeout"
              label={t("st.task.reasonTimeout")}
              value={draft.tasks.reason.timeout}
              onChange={(v) => setTasks({ reason: { ...draft.tasks.reason, timeout: v } })}
              suffix={t("st.unit.seconds")}
            />
            <NumberField
              id="task-reason-intents"
              label={t("st.task.reasonIntents")}
              value={draft.tasks.reason.max_intents}
              onChange={(v) => setTasks({ reason: { ...draft.tasks.reason, max_intents: v } })}
            />
            <NumberField
              id="task-explore-timeout"
              label={t("st.task.exploreTimeout")}
              value={draft.tasks.explore.timeout}
              onChange={(v) => setTasks({ explore: { ...draft.tasks.explore, timeout: v } })}
              suffix={t("st.unit.seconds")}
            />
            <NumberField
              id="task-explore-conclude"
              label={t("st.task.exploreConclude")}
              value={draft.tasks.explore.conclude_timeout}
              onChange={(v) =>
                setTasks({ explore: { ...draft.tasks.explore, conclude_timeout: v } })
              }
              suffix={t("st.unit.seconds")}
            />
          </div>
        </Card>
        </div>

        <div className={section === "container" ? "grid items-start gap-5 lg:grid-cols-2" : "hidden"}>
        <Card className="glass-card space-y-5 rounded-xl p-6">
          <div className="flex items-center justify-between">
            <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.container")}</h2>
            <RestartBadge />
          </div>
          {draft.container ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="ct-image">{t("st.ct.image")}</Label>
                <Input
                  id="ct-image"
                  value={draft.container.image}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? { ...d, container: { ...d.container, image: e.target.value } }
                        : d
                    )
                  }
                  className="font-mono"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="ct-network">{t("st.ct.network")}</Label>
                <Input
                  id="ct-network"
                  value={draft.container.network_mode}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? { ...d, container: { ...d.container, network_mode: e.target.value } }
                        : d
                    )
                  }
                  className="font-mono"
                />
              </div>
              <div className="space-y-2">
                <Label>{t("st.ct.completedAction")}</Label>
                <Select
                  value={draft.container.completed_action}
                  onValueChange={(v) =>
                    setDraft((d) =>
                      d && d.container
                        ? {
                            ...d,
                            container: {
                              ...d.container,
                              completed_action: v as "stop" | "remove" | "keep",
                            },
                          }
                        : d
                    )
                  }
                >
                  <SelectTrigger className="w-full font-mono">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="stop">{t("st.ct.act.stop")}</SelectItem>
                    <SelectItem value="remove">{t("st.ct.act.remove")}</SelectItem>
                    <SelectItem value="keep">{t("st.ct.act.keep")}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="ct-attachments">{t("st.ct.attachmentsDir")}</Label>
                <Input
                  id="ct-attachments"
                  value={draft.container.attachments_dir ?? ""}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? {
                            ...d,
                            container: {
                              ...d.container,
                              attachments_dir: e.target.value.trim() || null,
                            },
                          }
                        : d
                    )
                  }
                  placeholder="C:\Users\you\.local\share\zorvyn\attachments"
                  className="font-mono"
                />
                <p className="text-[12px] text-muted-foreground/70">
                  {t("st.ct.attachmentsDir.hint")}
                </p>
              </div>
              <div className="space-y-2">
                <Label htmlFor="ct-mem">{t("st.ct.mem")}</Label>
                <Input
                  id="ct-mem"
                  value={draft.container.mem_limit ?? ""}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? {
                            ...d,
                            container: {
                              ...d.container,
                              mem_limit: e.target.value.trim() || null,
                            },
                          }
                        : d
                    )
                  }
                  placeholder="4g"
                  className="font-mono"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="ct-cpu">CPU 核数上限</Label>
                <Input
                  id="ct-cpu"
                  type="number"
                  step="0.5"
                  min={0.5}
                  value={draft.container.cpu_limit ?? ""}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? {
                            ...d,
                            container: {
                              ...d.container,
                              cpu_limit: e.target.value.trim()
                                ? Number(e.target.value)
                                : null,
                            },
                          }
                        : d
                    )
                  }
                  placeholder="2.0"
                  className="font-mono"
                />
                <p className="text-[12px] text-muted-foreground/70">
                  单容器最大可用 CPU 核数（如 2.0），防止并发爆破打满宿主机；留空不限制。
                </p>
              </div>
              <div className="space-y-2">
                <Label htmlFor="ct-pids">{t("st.ct.pids")}</Label>
                <Input
                  id="ct-pids"
                  type="number"
                  min={0}
                  value={draft.container.pids_limit ?? ""}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? {
                            ...d,
                            container: {
                              ...d.container,
                              pids_limit: e.target.value.trim()
                                ? Number(e.target.value)
                                : null,
                            },
                          }
                        : d
                    )
                  }
                  placeholder="512"
                  className="font-mono"
                />
                <p className="text-[12px] text-muted-foreground/70">
                  {t("st.ct.pids.hint")}
                </p>
              </div>
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="ct-caps">{t("st.ct.caps")}</Label>
                <Input
                  id="ct-caps"
                  value={draft.container.cap_add.join(",")}
                  onChange={(e) =>
                    setDraft((d) =>
                      d && d.container
                        ? {
                            ...d,
                            container: {
                              ...d.container,
                              cap_add: e.target.value
                                .split(",")
                                .map((s) => s.trim())
                                .filter(Boolean),
                            },
                          }
                        : d
                    )
                  }
                  placeholder={t("st.ct.caps.placeholder")}
                  className="font-mono"
                />
              </div>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">{t("st.ct.noContainer")}</p>
          )}
        </Card>

        <Card className="glass-card space-y-4 rounded-xl p-6">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.oob")}</h2>
              <p className="mt-1 text-xs text-muted-foreground">{t("st.oob.desc")}</p>
            </div>
            <HotBadge />
          </div>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="oob-host" className="text-xs">{t("st.oob.host")}</Label>
              <Input
                id="oob-host"
                value={oobHost}
                onChange={(e) => setOobHost(e.target.value)}
                placeholder="1.2.3.4 或 1.2.3.4:4444"
                className="font-mono text-xs"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="oob-http" className="text-xs">{t("st.oob.http")}</Label>
              <Input
                id="oob-http"
                value={oobHttpUrl}
                onChange={(e) => setOobHttpUrl(e.target.value)}
                placeholder="https://xxxx.oast.fun"
                className="font-mono text-xs"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="oob-dns" className="text-xs">{t("st.oob.dns")}</Label>
              <Input
                id="oob-dns"
                value={oobDnsDomain}
                onChange={(e) => setOobDnsDomain(e.target.value)}
                placeholder="xxxx.dnslog.cn"
                className="font-mono text-xs"
              />
            </div>
          </div>
        </Card>

        <Card className="glass-card space-y-4 rounded-xl p-6">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.env")}</h2>
              <p className="mt-1 text-xs text-muted-foreground">
                {t("st.env.desc")}
              </p>
            </div>
            <HotBadge />
          </div>
          {envEntries.map((entry) => (
            <div key={entry.id} className="flex items-center gap-2">
              <Input
                value={entry.key}
                onChange={(e) => {
                  const nextKey = e.target.value;
                  setEnvEntries((rows) =>
                    rows.map((r) => (r.id === entry.id ? { ...r, key: nextKey } : r))
                  );
                }}
                placeholder="KEY"
                className="flex-1 font-mono text-xs"
              />
              <Input
                value={entry.value}
                onChange={(e) => {
                  const nextVal = e.target.value;
                  setEnvEntries((rows) =>
                    rows.map((r) => (r.id === entry.id ? { ...r, value: nextVal } : r))
                  );
                }}
                placeholder="value"
                className="flex-1 font-mono text-xs"
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={() =>
                  setEnvEntries((rows) => rows.filter((r) => r.id !== entry.id))
                }
              >
                <Trash2 className="size-3.5 text-muted-foreground" />
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              nextEnvIdRef.current += 1;
              setEnvEntries((rows) => [
                ...rows,
                { id: `env-new-${nextEnvIdRef.current}`, key: "", value: "" },
              ]);
            }}
          >
            <Plus className="size-3.5" /> {t("st.env.add")}
          </Button>
        </Card>

        <Card className="hidden">
          <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.language")}</h2>
          <div className="space-y-2">
            <Select value={lang} onValueChange={(v) => setLang(v as Lang)}>
              <SelectTrigger className="w-full sm:w-56">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="zh">{t("st.lang.zh")}</SelectItem>
                <SelectItem value="en">{t("st.lang.en")}</SelectItem>
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">{t("st.language.desc")}</p>
          </div>
        </Card>

        </div>

        <div className="flex items-center gap-3">
          <Button type="submit" disabled={saving}>
            {saving ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
            {t("st.save")}
          </Button>
          <Button
            type="button"
            variant="ghost"
            onClick={async () => {
              // 等 revalidation 完成，用 fresh 数据回填 draft（置 null 只能等
              // effect 下一轮回填，若 revalidate 尚未完成会用旧缓存）。
              const fresh = await mutate();
              if (!fresh) return;
              setDraft({
                runtime: { ...fresh.runtime },
                tasks: {
                  bootstrap: { ...fresh.tasks.bootstrap },
                  reason: { ...fresh.tasks.reason },
                  explore: { ...fresh.tasks.explore },
                },
                container: fresh.container ? { ...fresh.container, cap_add: [...fresh.container.cap_add] } : null,
                local: fresh.local ? { ...fresh.local } : null,
                common_env: { ...fresh.common_env },
              });
            }}
          >
            <RotateCcw className="size-4" />
            {t("st.reset")}
          </Button>
        </div>
      </form>

      {/* WatchdogCard 的输入框各自管理 state，必须留在主 form 之外：
          在 form 内的话按 Enter 会触发隐式提交，保存的是不含这些改动的主 draft，
          用户看到「已保存」toast 但卡片改动被静默丢弃。 */}
      <div className={section === "notify" ? "grid items-start gap-5 lg:grid-cols-2" : "hidden"}>
        <WatchdogCard />
        <Card className="glass-card flex flex-col justify-between gap-4 rounded-xl p-6">
          <div>
            <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
              <BookMarked className="size-4" /> {t("kb.manage.title")}
            </h2>
            <p className="mt-1.5 text-xs leading-relaxed text-muted-foreground">
              {t("kb.settings.redirect")}
            </p>
          </div>
          <div>
            <Button asChild variant="outline" size="sm" className="font-mono text-xs">
              <Link href="/knowledge">
                {t("kb.settings.open")}
                <ArrowUpRight className="size-3.5" />
              </Link>
            </Button>
          </div>
        </Card>
      </div>

      <div className={section === "system" ? "space-y-5" : "hidden"}>
        <Card className="glass-card space-y-4 rounded-xl p-6">
          <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.language")}</h2>
          <div className="flex flex-wrap items-center gap-3">
            <Select value={lang} onValueChange={(v) => setLang(v as Lang)}>
              <SelectTrigger className="w-44 font-mono text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="zh">{t("st.lang.zh")}</SelectItem>
                <SelectItem value="en">{t("st.lang.en")}</SelectItem>
              </SelectContent>
            </Select>
            <p className="text-xs text-muted-foreground">{t("st.language.desc")}</p>
          </div>
        </Card>

      <Card className="glass-card flex flex-col gap-4 rounded-xl p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.backup")}</h2>
            <p className="mt-1 text-xs text-muted-foreground">{t("st.backup.desc")}</p>
          </div>
          <Button
            variant="outline"
            className="shrink-0 font-mono text-xs"
            disabled={backingUp}
            onClick={downloadBackup}
          >
            {backingUp ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <DatabaseBackup className="size-3.5" />
            )}
            {t("st.downloadBackup")}
          </Button>
        </div>
        <Separator />
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="section-title font-mono text-sm font-semibold">{t("st.card.maintenance")}</h2>
            <p className="mt-1 text-xs text-muted-foreground">
              {maintenance
                ? t("st.maintenance.desc", {
                    count: maintenance.events_total.toLocaleString(),
                    size: formatDbSize(maintenance.db_size_bytes),
                  })
                : t("st.statsLoading")}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Select value={keepDays} onValueChange={setKeepDays}>
              <SelectTrigger className="h-9 w-28 font-mono text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="3">{t("st.keepDays", { n: 3 })}</SelectItem>
                <SelectItem value="7">{t("st.keepDays", { n: 7 })}</SelectItem>
                <SelectItem value="30">{t("st.keepDays", { n: 30 })}</SelectItem>
              </SelectContent>
            </Select>
            <Button
              variant="outline"
              className="font-mono text-xs"
              disabled={pruning}
              onClick={handlePrune}
            >
              {pruning ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Eraser className="size-3.5" />
              )}
              {t("st.prune")}
            </Button>
          </div>
        </div>
      </Card>
      </div>
    </div>
  );
}
