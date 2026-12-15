"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Plug, PlugZap } from "lucide-react";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import {
  fetchPlatformConfig,
  testPlatformConnection,
  updatePlatformConfig,
  type PlatformConfigView,
  type PlatformType,
} from "@/lib/zorvyn";
import { useLang } from "@/lib/i18n";
import { cn } from "@/lib/utils";

interface PlatformDialogProps {
  competitionId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** 赛事级 CTFd/GZCTF 绑定：导入免填地址，flag 验证正确后可自动回传。 */
export function PlatformDialog({ competitionId, open, onOpenChange }: PlatformDialogProps) {
  const { t } = useLang();
  const [config, setConfig] = React.useState<PlatformConfigView | null>(null);
  const [platform, setPlatform] = React.useState<PlatformType>("none");
  const [baseUrl, setBaseUrl] = React.useState("");
  const [token, setToken] = React.useState("");
  const [autoSubmit, setAutoSubmit] = React.useState(false);
  const [autoSyncMinutes, setAutoSyncMinutes] = React.useState("0");
  const [loading, setLoading] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [testing, setTesting] = React.useState(false);
  const [testDetail, setTestDetail] = React.useState<{ ok: boolean; text: string } | null>(null);

  React.useEffect(() => {
    if (!open) return;
    setLoading(true);
    setToken("");
    setTestDetail(null);
    fetchPlatformConfig(competitionId)
      .then((view) => {
        setConfig(view);
        setPlatform(view.platform);
        setBaseUrl(view.base_url);
        setAutoSubmit(view.auto_submit);
        setAutoSyncMinutes(String(view.auto_sync_minutes ?? 0));
      })
      .catch((error) => {
        toast.error(t("ch.toast.actionFailed"), {
          description: error instanceof Error ? error.message : String(error),
        });
      })
      .finally(() => setLoading(false));
  }, [open, competitionId, t]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (platform !== "none" && platform !== "ctfplus" && !baseUrl.trim().startsWith("http")) {
      toast.error(t("ch.platform.urlHint"));
      return;
    }
    setSaving(true);
    try {
      // token 留空 = 保留原值（后端把掩码/空视作不变），仅 platform 切到 none 时清空。
      const view = await updatePlatformConfig(competitionId, {
        platform,
        base_url: baseUrl.trim(),
        token: token.trim() || (platform === "none" ? "" : null),
        auto_submit: autoSubmit,
        auto_sync_minutes: platform === "none" ? 0 : Number(autoSyncMinutes) || 0,
      });
      setConfig(view);
      setToken("");
      toast.success(t("ch.platform.saved"));
      onOpenChange(false);
    } catch (error) {
      toast.error(t("ch.toast.actionFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setSaving(false);
    }
  }

  // 用当前表单值实测平台连通性；token 留空即回退已保存值。
  async function handleTest() {
    if (platform === "none") return;
    setTesting(true);
    setTestDetail(null);
    try {
      const result = await testPlatformConnection(competitionId, {
        platform,
        base_url: baseUrl.trim(),
        token: token.trim() || "***",
      });
      setTestDetail({ ok: result.ok, text: result.detail });
      if (result.ok) toast.success(t("ch.platform.testOk"), { description: result.detail });
      else toast.warning(t("ch.platform.testFail"), { description: result.detail });
    } catch (error) {
      setTestDetail({
        ok: false,
        text: error instanceof Error ? error.message : String(error),
      });
      toast.error(t("ch.platform.testFail"), {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setTesting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-sm">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle className="font-mono">{t("ch.platform.title")}</DialogTitle>
            <DialogDescription>{t("ch.platform.desc")}</DialogDescription>
          </DialogHeader>
          {loading ? (
            <div className="flex h-28 items-center justify-center">
              <Loader2 className="size-5 animate-spin text-muted-foreground" />
            </div>
          ) : (
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <Label>{t("ch.platform.type")}</Label>
                <Select value={platform} onValueChange={(value) => setPlatform(value as PlatformType)}>
                  <SelectTrigger className="font-mono">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">{t("ch.platform.none")}</SelectItem>
                    <SelectItem value="ctfd">CTFd</SelectItem>
                    <SelectItem value="gzctf">GZCTF</SelectItem>
                    <SelectItem value="ctfplus">CTF+ AI 评测</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              {platform !== "none" && (
                <>
                  <div className="space-y-2">
                    <Label htmlFor="platform-url">
                      {platform === "ctfplus" ? "评测 Run ID" : t("ch.platform.url")}
                    </Label>
                    <Input
                      id="platform-url"
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                      placeholder={
                        platform === "ctfplus"
                          ? "例如 fdf7d0d3-7821-4d24-a934-8f8ec82dbf42"
                          : t("ch.platform.urlHint")
                      }
                      className="font-mono"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="platform-token">{t("ch.platform.token")}</Label>
                    <Input
                      id="platform-token"
                      type="password"
                      value={token}
                      onChange={(e) => setToken(e.target.value)}
                      placeholder={
                        config?.token_masked
                          ? `${t("ch.platform.tokenKeep")}（${config.token_masked}）`
                          : platform === "ctfplus"
                            ? "ctfp_ai_...（CTF+ AI 子身份凭证）"
                            : t("ch.platform.tokenHint")
                      }
                      className="font-mono"
                      autoComplete="off"
                    />
                    <p className="text-[11px] text-muted-foreground/70">
                      {platform === "ctfplus"
                        ? "填写 CTF+ 评测子身份的 ctfp_ai_... 凭证（安全通过 stdin 传入，不落盘日志）"
                        : t("ch.platform.tokenHint")}
                    </p>
                  </div>
                  <label className="flex cursor-pointer items-center justify-between gap-3 rounded-lg border border-border/60 px-3 py-2.5">
                    <span className="text-xs">{t("ch.platform.autoSubmit")}</span>
                    <Switch checked={autoSubmit} onCheckedChange={setAutoSubmit} />
                  </label>
                  <div className="space-y-1.5">
                    <Label>{t("ch.platform.autoSync")}</Label>
                    <Select value={autoSyncMinutes} onValueChange={setAutoSyncMinutes}>
                      <SelectTrigger className="font-mono text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="0">{t("ch.platform.autoSync.off")}</SelectItem>
                        <SelectItem value="5">{t("ch.platform.autoSync.every", { n: 5 })}</SelectItem>
                        <SelectItem value="15">{t("ch.platform.autoSync.every", { n: 15 })}</SelectItem>
                        <SelectItem value="30">{t("ch.platform.autoSync.every", { n: 30 })}</SelectItem>
                        <SelectItem value="60">{t("ch.platform.autoSync.every", { n: 60 })}</SelectItem>
                      </SelectContent>
                    </Select>
                    <p className="text-[11px] text-muted-foreground/75">
                      {t("ch.platform.autoSync.hint")}
                    </p>
                  </div>
                </>
              )}
            </div>
          )}
          <DialogFooter className="gap-2">
            <Button
              type="button"
              variant="outline"
              className="flex-1"
              disabled={loading || saving || testing || platform === "none"}
              onClick={() => void handleTest()}
            >
              {testing ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <PlugZap className="size-4" />
              )}
              {testing ? t("ch.platform.testing") : t("ch.platform.test")}
            </Button>
            <Button type="submit" disabled={loading || saving} className="flex-1">
              {saving ? <Loader2 className="size-4 animate-spin" /> : <Plug className="size-4" />}
              {t("ch.platform.save")}
            </Button>
          </DialogFooter>
          {testDetail && (
            <p
              className={cn(
                "mt-2 break-all rounded-md border px-2.5 py-1.5 font-mono text-[11px]",
                testDetail.ok
                  ? "border-success/40 bg-success/10 text-success"
                  : "border-warning/40 bg-warning/10 text-warning",
              )}
            >
              {testDetail.text}
            </p>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
}
