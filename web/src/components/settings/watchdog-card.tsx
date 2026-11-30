"use client";

import * as React from "react";
import useSWR from "swr";
import { toast } from "sonner";
import { Bell, Dog, Loader2, Plus, RotateCcw, Save, Send, Trash2 } from "lucide-react";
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
import { Switch } from "@/components/ui/switch";
import { useLang, type DictKey } from "@/lib/i18n";
import {
  fetchWatchdogConfig,
  updateWatchdogConfig,
  testNotifyTarget,
  type NotifyTarget,
  type NotifyTargetType,
  type StagnationConfig,
} from "@/lib/zorvyn";

const NOTIFY_TYPE_KEYS: Record<NotifyTargetType, DictKey> = {
  ntfy: "st.wd.type.ntfy",
  bark: "st.wd.type.bark",
  wecom: "st.wd.type.wecom",
  feishu: "st.wd.type.feishu",
  dingtalk: "st.wd.type.dingtalk",
  discord: "st.wd.type.discord",
  webhook: "st.wd.type.webhook",
};

const NOTIFY_URL_PLACEHOLDER: Record<NotifyTargetType, string> = {
  ntfy: "https://ntfy.sh/my-topic",
  bark: "https://api.day.app/your-key",
  wecom: "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...",
  feishu: "https://open.feishu.cn/open-apis/bot/v2/hook/...",
  dingtalk: "https://oapi.dingtalk.com/robot/send?access_token=...",
  discord: "https://discord.com/api/webhooks/...",
  webhook: "https://example.com/zorvyn-hook",
};

export function WatchdogCard() {
  const { data, mutate, isLoading, error } = useSWR("watchdog", fetchWatchdogConfig);
  const [stagnation, setStagnation] = React.useState<StagnationConfig | null>(null);
  const [targets, setTargets] = React.useState<NotifyTarget[]>([]);
  const [saving, setSaving] = React.useState(false);
  const [testingUrl, setTestingUrl] = React.useState<string | null>(null);
  const { t } = useLang();

  // 用「数据版本号」而非 null-guard 回填：null-guard 在 Reset（置 null 再等
  // revalidate）时会立刻用旧缓存回填并把 guard 堵死，表单永远显示旧值。
  // 数据每变一次回填一次，Reset 后等到的 fresh 数据自然覆盖表单。
  const backfilledRef = React.useRef<string | null>(null);
  React.useEffect(() => {
    if (!data) return;
    const version = `${data.stagnation.no_progress_minutes}:${data.stagnation.enabled}:${data.stagnation.inject_hint}:${data.stagnation.max_cost_usd_per_challenge ?? 0}:${data.stagnation.max_intents_per_challenge ?? 0}:${data.notifications.targets.length}`;
    if (backfilledRef.current === version) return;
    backfilledRef.current = version;
    setStagnation({ ...data.stagnation });
    setTargets(data.notifications.targets.map((entry) => ({ ...entry })));
  }, [data]);

  if (error) {
    return (
      <Card className="glass-card rounded-xl p-6">
        <p className="font-mono text-sm text-destructive">{t("st.wd.loadFailed")}</p>
        <p className="mt-1 text-xs text-muted-foreground">{String(error.message ?? error)}</p>
      </Card>
    );
  }

  if (isLoading || !stagnation) {
    return (
      <Card className="glass-card rounded-xl p-6">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="mt-4 h-24 rounded-lg" />
      </Card>
    );
  }

  async function handleSave() {
    setSaving(true);
    try {
      await updateWatchdogConfig({
        stagnation: stagnation ?? undefined,
        notifications: { targets },
      });
      toast.success(t("st.wd.toast.saved"));
      await mutate();
    } catch (err) {
      toast.error(t("st.wd.toast.saveFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleTest(target: NotifyTarget) {
    setTestingUrl(target.url);
    try {
      const result = await testNotifyTarget({ type: target.type, url: target.url });
      if (result.ok) {
        toast.success(t("st.wd.toast.testOk"));
      } else {
        toast.error(t("st.wd.toast.testFailed"));
      }
    } catch (err) {
      toast.error(t("st.wd.toast.testFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setTestingUrl(null);
    }
  }

  return (
    <Card className="glass-card space-y-5 rounded-xl p-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
            <Dog className="size-4" /> {t("st.wd.title")}
          </h2>
          <p className="mt-1 text-xs text-muted-foreground">{t("st.wd.desc")}</p>
        </div>
      </div>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <Label htmlFor="wd-enabled">{t("st.wd.enabled")}</Label>
          <Switch
            id="wd-enabled"
            checked={stagnation.enabled}
            onCheckedChange={(checked) => setStagnation({ ...stagnation, enabled: checked })}
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="wd-minutes">{t("st.wd.minutes")}</Label>
            <div className="flex items-center gap-2">
              <Input
                id="wd-minutes"
                type="number"
                min={10}
                value={stagnation.no_progress_minutes}
                onChange={(e) =>
                  setStagnation({
                    ...stagnation,
                    no_progress_minutes: Number(e.target.value) || 10,
                  })
                }
                className="font-mono"
              />
              <span className="font-mono text-xs text-muted-foreground">{t("st.unit.minutes")}</span>
            </div>
          </div>
          <div className="flex items-center justify-between">
            <Label htmlFor="wd-hint" className="text-sm">
              {t("st.wd.injectHint")}
            </Label>
            <Switch
              id="wd-hint"
              checked={stagnation.inject_hint}
              onCheckedChange={(checked) => setStagnation({ ...stagnation, inject_hint: checked })}
            />
          </div>
        </div>
      </div>

      <Separator />

      <div className="space-y-3">
        <div>
          <Label>{t("st.card.budget")}</Label>
          <p className="mt-0.5 text-xs text-muted-foreground">{t("st.budget.desc")}</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="wd-max-cost">{t("st.budget.maxCost")}</Label>
            <Input
              id="wd-max-cost"
              type="number"
              min={0}
              step={0.5}
              value={stagnation.max_cost_usd_per_challenge ?? 0}
              onChange={(e) =>
                setStagnation({
                  ...stagnation,
                  max_cost_usd_per_challenge: Math.max(0, Number(e.target.value) || 0),
                })
              }
              className="font-mono"
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="wd-max-intents">{t("st.budget.maxIntents")}</Label>
            <Input
              id="wd-max-intents"
              type="number"
              min={0}
              step={1}
              value={stagnation.max_intents_per_challenge ?? 0}
              onChange={(e) =>
                setStagnation({
                  ...stagnation,
                  max_intents_per_challenge: Math.max(0, Math.floor(Number(e.target.value) || 0)),
                })
              }
              className="font-mono"
            />
          </div>
        </div>
      </div>

      <Separator />

      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <Bell className="size-4 text-muted-foreground" />
          <Label>{t("st.wd.targets")}</Label>
        </div>
        {targets.map((target, index) => (
          <div key={index} className="flex flex-wrap items-center gap-2">
            <Select
              value={target.type}
              onValueChange={(v) =>
                setTargets((current) =>
                  current.map((entry, i) =>
                    i === index ? { ...entry, type: v as NotifyTargetType } : entry
                  )
                )
              }
            >
              <SelectTrigger className="w-28 shrink-0 font-mono text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.keys(NOTIFY_TYPE_KEYS) as NotifyTargetType[]).map((typeKey) => (
                  <SelectItem key={typeKey} value={typeKey}>
                    {t(NOTIFY_TYPE_KEYS[typeKey])}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Input
              value={target.url}
              onChange={(e) =>
                setTargets((current) =>
                  current.map((entry, i) =>
                    i === index ? { ...entry, url: e.target.value } : entry
                  )
                )
              }
              placeholder={NOTIFY_URL_PLACEHOLDER[target.type]}
              className="min-w-40 flex-1 font-mono text-xs"
            />
            <Switch
              checked={target.enabled}
              onCheckedChange={(checked) =>
                setTargets((current) =>
                  current.map((entry, i) =>
                    i === index ? { ...entry, enabled: checked } : entry
                  )
                )
              }
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              title={t("st.wd.test")}
              disabled={!target.url || testingUrl === target.url}
              onClick={() => handleTest(target)}
            >
              {testingUrl === target.url ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Send className="size-3.5" />
              )}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => setTargets((current) => current.filter((_, i) => i !== index))}
            >
              <Trash2 className="size-3.5 text-muted-foreground" />
            </Button>
          </div>
        ))}
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              setTargets((current) => [...current, { type: "ntfy", url: "", enabled: true }])
            }
          >
            <Plus className="size-3.5" /> {t("st.wd.addTarget")}
          </Button>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <Button type="button" size="sm" disabled={saving} onClick={handleSave}>
          {saving ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}
          {t("st.wd.save")}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={async () => {
            // 等 revalidation 完成拿 fresh 数据——直接回填，不依赖 null-guard effect
            //（置 null 后旧缓存下一帧就回填，guard 堵死，永远显示旧值）。
            const fresh = await mutate();
            if (fresh) {
              setStagnation({ ...fresh.stagnation });
              setTargets(fresh.notifications.targets.map((entry) => ({ ...entry })));
              backfilledRef.current = `${fresh.stagnation.no_progress_minutes}:${fresh.stagnation.enabled}:${fresh.stagnation.inject_hint}:${fresh.notifications.targets.length}`;
            }
          }}
        >
          <RotateCcw className="size-4" />
          {t("st.reset")}
        </Button>
      </div>
    </Card>
  );
}
