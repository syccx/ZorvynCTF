"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Plus, Save, Trash2 } from "lucide-react";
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
import { Switch } from "@/components/ui/switch";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";
import {
  createWorker,
  updateWorker,
  type TaskType,
  type WorkerCategory,
  type WorkerConfigOut,
  type WorkerUpsert,
  type WorkerType,
} from "@/lib/zorvyn";
import { PROVIDER_PRESETS, PRESET_HINT_KEYS, PRESET_LABEL_KEYS, inferPreset, isKnownEnvKey } from "@/lib/providers";
import { useLang, type DictKey } from "@/lib/i18n";

const ALL_TASK_TYPES: TaskType[] = ["bootstrap", "reason", "explore"];

const TASK_TYPE_KEYS: Record<TaskType, DictKey> = {
  bootstrap: "wf.task.bootstrap",
  reason: "wf.task.reason",
  explore: "wf.task.explore",
};

const ALL_CATEGORIES: WorkerCategory[] = ["web", "pwn", "crypto", "reverse", "misc", "other"];

interface RoleTemplate {
  id: string;
  labelKey: DictKey;
  taskTypes: TaskType[];
  categories: WorkerCategory[];
  maxRunning: number;
  priority: number;
}

const ROLE_TEMPLATES: RoleTemplate[] = [
  {
    id: "reason",
    labelKey: "wf.role.reason",
    taskTypes: ["reason"],
    categories: [],
    maxRunning: 2,
    priority: 1,
  },
  {
    id: "executor",
    labelKey: "wf.role.executor",
    taskTypes: ["bootstrap", "explore"],
    categories: [],
    maxRunning: 2,
    priority: 2,
  },
  {
    id: "binCrypto",
    labelKey: "wf.role.binCrypto",
    taskTypes: ["bootstrap", "reason", "explore"],
    categories: ["pwn", "reverse", "crypto"],
    maxRunning: 2,
    priority: 1,
  },
  {
    id: "webMisc",
    labelKey: "wf.role.webMisc",
    taskTypes: ["bootstrap", "reason", "explore"],
    categories: ["web", "misc"],
    maxRunning: 2,
    priority: 1,
  },
  {
    id: "generalist",
    labelKey: "wf.role.generalist",
    taskTypes: ["bootstrap", "reason", "explore"],
    categories: [],
    maxRunning: 1,
    priority: 5,
  },
];

const CATEGORY_KEYS: Record<WorkerCategory, DictKey> = {
  web: "cat.web",
  pwn: "cat.pwn",
  crypto: "cat.crypto",
  reverse: "cat.reverse",
  misc: "cat.misc",
  other: "cat.other",
};

interface WorkerFormProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Existing worker to edit, or null to create a new one. */
  worker: WorkerConfigOut | null;
  /** Dispatcher tick in seconds, for the "auto loaded in ~Ns" hint. */
  intervalSeconds: number;
  onSaved: () => void;
}

export function WorkerForm({
  open,
  onOpenChange,
  worker,
  intervalSeconds,
  onSaved,
}: WorkerFormProps) {
  const [name, setName] = React.useState("");
  const [presetId, setPresetId] = React.useState("anthropic");
  const [model, setModel] = React.useState("");
  const [baseUrl, setBaseUrl] = React.useState("");
  const [apiKey, setApiKey] = React.useState("");
  const [taskTypes, setTaskTypes] = React.useState<TaskType[]>(ALL_TASK_TYPES);
  const [categories, setCategories] = React.useState<WorkerCategory[]>([]);
  const [maxRunning, setMaxRunning] = React.useState(1);
  const [priority, setPriority] = React.useState(0);
  const [enabled, setEnabled] = React.useState(true);
  const [extraEnv, setExtraEnv] = React.useState<{ key: string; value: string }[]>([]);
  const [saving, setSaving] = React.useState(false);
  const { t } = useLang();

  const preset = PROVIDER_PRESETS.find((p) => p.id === presetId) ?? PROVIDER_PRESETS[0];

  React.useEffect(() => {
    if (!open) return;
    if (worker) {
      const inferred = inferPreset(worker.type, worker.env);
      setName(worker.name);
      setPresetId(inferred.id);
      setModel(worker.env[inferred.modelKey ?? ""] ?? "");
      setBaseUrl(worker.env[inferred.baseUrlKey ?? ""] ?? "");
      setApiKey(worker.env[inferred.apiKeyKey ?? ""] ?? "");
      setTaskTypes(worker.task_types.length ? worker.task_types : ALL_TASK_TYPES);
      setCategories(worker.categories ?? []);
      setMaxRunning(worker.max_running);
      setPriority(worker.priority);
      setEnabled(worker.enabled);
      setExtraEnv(
        Object.entries(worker.env)
          .filter(([key]) => !isKnownEnvKey(key))
          .map(([key, value]) => ({ key, value }))
      );
    } else {
      setName("");
      setPresetId("anthropic");
      setModel("");
      setBaseUrl("");
      setApiKey("");
      setTaskTypes(ALL_TASK_TYPES);
      setCategories([]);
      setMaxRunning(1);
      setPriority(0);
      setEnabled(true);
      setExtraEnv([]);
    }
  }, [open, worker]);

  function applyPreset(nextId: string) {
    setPresetId(nextId);
    const next = PROVIDER_PRESETS.find((p) => p.id === nextId);
    if (!next) return;
    setBaseUrl(next.baseUrlPlaceholder);
    setModel(next.modelPlaceholder);
  }

  function toggleTaskType(taskType: TaskType) {
    setTaskTypes((current) =>
      current.includes(taskType)
        ? current.filter((t) => t !== taskType)
        : [...current, taskType]
    );
  }

  function toggleCategory(category: WorkerCategory) {
    setCategories((current) =>
      current.includes(category)
        ? current.filter((c) => c !== category)
        : [...current, category]
    );
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      toast.error(t("wf.err.name"));
      return;
    }
    if (taskTypes.length === 0) {
      toast.error(t("wf.err.taskTypes"));
      return;
    }
    const env: Record<string, string> = {};
    if (preset.modelKey && model.trim()) env[preset.modelKey] = model.trim();
    if (preset.baseUrlKey && baseUrl.trim()) env[preset.baseUrlKey] = baseUrl.trim();
    if (preset.apiKeyKey) {
      if (apiKey) {
        env[preset.apiKeyKey] = apiKey;
      } else if (worker && worker.env[preset.apiKeyKey]) {
        // 编辑时清空 = 想保留旧密钥（placeholder 也是这么承诺的）。空串不进 env
        // 会被后端整体替换语义当成「删掉这个 key」，worker 静默坏掉——回传掩码值，
        // 后端 _resolve_env_update 识别掩码保留旧值。真想删除密钥：去 extraEnv 里删行。
        env[preset.apiKeyKey] = worker.env[preset.apiKeyKey];
      }
    }
    for (const row of extraEnv) {
      if (row.key.trim()) env[row.key.trim()] = row.value;
    }

    const body: WorkerUpsert = {
      name: name.trim(),
      type: preset.type as WorkerType,
      task_types: taskTypes,
      categories,
      max_running: maxRunning,
      priority,
      enabled,
      env,
    };

    setSaving(true);
    try {
      if (worker) {
        await updateWorker(worker.id, body);
        toast.success(t("wf.toast.updated", { name: body.name, n: intervalSeconds }));
      } else {
        await createWorker(body);
        toast.success(t("wf.toast.added", { name: body.name, n: intervalSeconds }));
      }
      onOpenChange(false);
      onSaved();
    } catch (error) {
      toast.error(t("wf.toast.saveFailed"), {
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
            <DrawerTitle className="font-mono">
              {worker ? t("wf.edit", { name: worker.name }) : t("wf.add")}
            </DrawerTitle>
            <DrawerDescription>{t("wf.desc")}</DrawerDescription>
          </DrawerHeader>

          <div className="flex-1 space-y-5 overflow-y-auto px-6 pb-6">
            <div className="space-y-2">
              <Label htmlFor="worker-preset">{t("wf.preset")}</Label>
              <Select value={presetId} onValueChange={applyPreset}>
                <SelectTrigger id="worker-preset" className="w-full">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {PROVIDER_PRESETS.map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      {t(PRESET_LABEL_KEYS[p.id])}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {PRESET_HINT_KEYS[preset.id] && (
                <p className="text-xs text-muted-foreground">{t(PRESET_HINT_KEYS[preset.id])}</p>
              )}
            </div>

            <div className="space-y-2">
              <Label htmlFor="worker-name">{t("wf.name")}</Label>
              <Input
                id="worker-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t("wf.name.placeholder")}
                className="font-mono"
              />
            </div>

            {preset.type !== "mock" && (
              <>
                <div className="space-y-2">
                  <Label htmlFor="worker-model">{t("wf.model")}</Label>
                  <Input
                    id="worker-model"
                    value={model}
                    onChange={(e) => setModel(e.target.value)}
                    placeholder={preset.modelPlaceholder}
                    className="font-mono"
                  />
                </div>
                {preset.baseUrlKey && (
                  <div className="space-y-2">
                    <Label htmlFor="worker-baseurl">{t("wf.baseUrl")}</Label>
                    <Input
                      id="worker-baseurl"
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      placeholder={preset.baseUrlPlaceholder}
                      className="font-mono"
                    />
                  </div>
                )}
                {preset.apiKeyKey && (
                  <div className="space-y-2">
                    <Label htmlFor="worker-apikey">{t("wf.apiKey")}</Label>
                    <Input
                      id="worker-apikey"
                      type="password"
                      value={apiKey}
                      onChange={(e) => setApiKey(e.target.value)}
                      placeholder={worker ? t("wf.apiKey.keep") : "sk-…"}
                      className="font-mono"
                      autoComplete="new-password"
                    />
                    <p className="font-mono text-[12px] text-muted-foreground">
                      env: {preset.apiKeyKey}
                    </p>
                  </div>
                )}
              </>
            )}

            <Separator />

            <div className="space-y-2">
              <Label>{t("wf.roleTemplates")}</Label>
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                {t("wf.roleTemplates.desc")}
              </p>
              <div className="flex flex-wrap gap-1.5">
                {ROLE_TEMPLATES.map((tpl) => (
                  <button
                    key={tpl.id}
                    type="button"
                    onClick={() => {
                      setTaskTypes(tpl.taskTypes);
                      setCategories(tpl.categories);
                      setMaxRunning(tpl.maxRunning);
                      setPriority(tpl.priority);
                    }}
                    className="rounded-md border border-primary/30 bg-primary/5 px-2.5 py-1 font-mono text-[11px] text-primary transition-colors hover:border-primary/60 hover:bg-primary/15"
                  >
                    {t(tpl.labelKey)}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <Label>{t("wf.taskTypes")}</Label>
              <div className="flex flex-wrap gap-2">
                {ALL_TASK_TYPES.map((taskType) => {
                  const active = taskTypes.includes(taskType);
                  return (
                    <button
                      key={taskType}
                      type="button"
                      onClick={() => toggleTaskType(taskType)}
                      className={cn(
                        "rounded-full border px-3 py-1 font-mono text-xs transition-colors",
                        active
                          ? "border-primary/60 bg-primary/15 text-primary"
                          : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground"
                      )}
                    >
                      {t(TASK_TYPE_KEYS[taskType])}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="space-y-2">
              <Label>{t("wf.categories")}</Label>
              <p className="text-[11px] leading-relaxed text-muted-foreground">
                {t("wf.categories.desc")}
              </p>
              <div className="flex flex-wrap gap-2">
                {ALL_CATEGORIES.map((category) => {
                  const active = categories.includes(category);
                  return (
                    <button
                      key={category}
                      type="button"
                      onClick={() => toggleCategory(category)}
                      className={cn(
                        "rounded-full border px-3 py-1 font-mono text-xs transition-colors",
                        active
                          ? "border-primary/60 bg-primary/15 text-primary"
                          : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground"
                      )}
                    >
                      {t(CATEGORY_KEYS[category])}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="worker-max">{t("wf.maxRunning")}</Label>
                <Input
                  id="worker-max"
                  type="number"
                  min={1}
                  value={maxRunning}
                  onChange={(e) => setMaxRunning(Number(e.target.value) || 1)}
                  className="font-mono"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="worker-priority">{t("wf.priority")}</Label>
                <Input
                  id="worker-priority"
                  type="number"
                  min={0}
                  value={priority}
                  onChange={(e) => setPriority(Number(e.target.value) || 0)}
                  className="font-mono"
                />
              </div>
            </div>

            <div className="flex items-center justify-between rounded-md border border-border bg-muted/30 px-4 py-3">
              <div>
                <div className="text-sm">{t("wf.enabled")}</div>
                <div className="text-xs text-muted-foreground">{t("wf.enabled.desc")}</div>
              </div>
              <Switch checked={enabled} onCheckedChange={setEnabled} />
            </div>

            <Separator />

            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label>{t("wf.extraEnv")}</Label>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setExtraEnv((rows) => [...rows, { key: "", value: "" }])}
                >
                  <Plus className="size-3.5" /> {t("wf.addRow")}
                </Button>
              </div>
              {extraEnv.map((row, index) => (
                <div key={index} className="flex items-center gap-2">
                  <Input
                    value={row.key}
                    onChange={(e) =>
                      setExtraEnv((rows) =>
                        rows.map((r, i) => (i === index ? { ...r, key: e.target.value } : r))
                      )
                    }
                    placeholder="KEY"
                    className="flex-1 font-mono text-xs"
                  />
                  <Input
                    value={row.value}
                    onChange={(e) =>
                      setExtraEnv((rows) =>
                        rows.map((r, i) => (i === index ? { ...r, value: e.target.value } : r))
                      )
                    }
                    placeholder="value"
                    className="flex-1 font-mono text-xs"
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    onClick={() =>
                      setExtraEnv((rows) => rows.filter((_, i) => i !== index))
                    }
                  >
                    <Trash2 className="size-3.5 text-muted-foreground" />
                  </Button>
                </div>
              ))}
            </div>
          </div>

          <DrawerFooter className="px-6 pb-6">
            <Button type="submit" disabled={saving}>
              {saving ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
              {t("wf.save")}
            </Button>
          </DrawerFooter>
        </form>
      </DrawerContent>
    </Drawer>
  );
}
