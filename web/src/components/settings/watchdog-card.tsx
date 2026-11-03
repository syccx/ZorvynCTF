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
} from "@/lib/cairn";

const NOTIFY_TYPE_KEYS: Record<NotifyTargetType, DictKey> = {
  ntfy: "st.wd.type.ntfy",
  bark: "st.wd.type.bark",
  wecom: "st.wd.type.wecom",
  webhook: "st.wd.type.webhook",
};

const NOTIFY_URL_PLACEHOLDER: Record<NotifyTargetType, string> = {
  ntfy: "https://ntfy.sh/my-topic",
  bark: "https://api.day.app/your-key",
  wecom: "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...",
  webhook: "https://example.com/cairn-hook",
};

export function WatchdogCard() {
  const { data, mutate, isLoading } = useSWR("watchdog", fetchWatchdogConfig);
  const [stagnation, setStagnation] = React.useState<StagnationConfig | null>(null);
  const [targets, setTargets] = React.useState<NotifyTarget[]>([]);
  const [saving, setSaving] = React.useState(false);
  const [testingUrl, setTestingUrl] = React.useState<string | null>(null);
  const { t } = useLang();

  React.useEffect(() => {
    if (data && stagnation === null) {
      setStagnation({ ...data.stagnation });
      setTargets(data.notifications.targets.map((entry) => ({ ...entry })));
    }
  }, [data, stagnation]);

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
          onClick={() => {
            setStagnation(null);
            mutate();
          }}
        >
          <RotateCcw className="size-4" />
          {t("st.reset")}
        </Button>
      </div>
    </Card>
  );
}
