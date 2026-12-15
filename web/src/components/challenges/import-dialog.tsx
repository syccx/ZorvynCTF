"use client";

import * as React from "react";
import { toast } from "sonner";
import { CloudDownload, FileUp, Loader2, Wand2 } from "lucide-react";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  createChallenge,
  fetchPlatformConfig,
  importFromPlatform,
  type ChallengeUpsert,
  type ImportFromPlatformResult,
  type PlatformConfigView,
} from "@/lib/zorvyn";
import { normalizeCategory } from "@/lib/categories";
import { useLang, type DictKey } from "@/lib/i18n";

interface ImportDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  competitionId: string;
  onSaved: () => void;
}

const SAMPLE = `[
  {
    "title": "Baby SQLi",
    "category": "web",
    "difficulty": 2,
    "points": 100,
    "description": "Login bypass at /login.",
    "env_url": "http://challenge.example.com:8080"
  },
  {
    "title": "ez_rsa",
    "category": "crypto",
    "difficulty": 3,
    "points": 200,
    "description": "n, e, c given."
  }
]`;

interface ImportItem {
  title: string;
  category: ReturnType<typeof normalizeCategory>;
  difficulty: number;
  points: number;
  description: string;
  env_url: string;
  goal_text: string;
  hints?: { content: string; creator: string }[];
}

type Translate = (key: DictKey, params?: Record<string, string | number>) => string;

function parseImport(raw: string, t: Translate): ImportItem[] {
  const data = JSON.parse(raw);
  const list = Array.isArray(data) ? data : [data];
  if (!list.length || list.some((item) => typeof item !== "object" || item === null)) {
    throw new Error(t("im.parse.err.array"));
  }
  return list.map((item: Record<string, unknown>, index: number) => {
    const title = typeof item.title === "string" ? item.title.trim() : "";
    if (!title) throw new Error(t("im.parse.err.title", { n: index + 1 }));
    const hint =
      typeof item.hint === "string" && item.hint.trim()
        ? [{ content: item.hint.trim(), creator: "human" }]
        : undefined;
    return {
      title,
      category: normalizeCategory(item.category),
      difficulty: clampNumber(item.difficulty, 0, 10),
      points: clampNumber(item.points, 0, Number.MAX_SAFE_INTEGER),
      description: str(item.description),
      env_url: str(item.env_url),
      goal_text: str(item.goal_text),
      hints: hint,
    };
  });
}

function str(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function clampNumber(value: unknown, min: number, max: number): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) return 0;
  return Math.min(max, Math.max(min, Math.floor(parsed)));
}

function summarizeImport(result: ImportFromPlatformResult, t: Translate): string {
  const skipped = result.skipped_count ?? 0;
  const updated = result.updated_count ?? 0;
  const main =
    skipped > 0 || updated > 0
      ? t("imp.syncSummary", {
          added: result.imported_count,
          updated,
          skipped,
          att: result.attachment_count,
        })
      : t("im.summary", { n: result.imported_count, a: result.attachment_count });
  if (!result.errors.length) return main;
  return t("im.summary.combined", {
    main,
    extra: t("im.summary.errors", { n: result.errors.length }),
  });
}

export function ImportDialog({
  open,
  onOpenChange,
  competitionId,
  onSaved,
}: ImportDialogProps) {
  const [mode, setMode] = React.useState<"json" | "platform">("json");
  const [text, setText] = React.useState("");
  const [importing, setImporting] = React.useState(false);
  const [progress, setProgress] = React.useState<{ done: number; total: number } | null>(null);
  const [platform, setPlatform] = React.useState<"ctfd" | "gzctf">("ctfd");
  const [baseUrl, setBaseUrl] = React.useState("");
  const [token, setToken] = React.useState("");
  const [limit, setLimit] = React.useState("50");
  // 批量导入默认先保持暂停，避免瞬间全开烧光算力与额度；用户可勾选取消。
  const [startPaused, setStartPaused] = React.useState(true);
  const [updateExisting, setUpdateExisting] = React.useState(false);
  // 赛事已绑定的平台配置：打开对话框时预填，token 留空提交即复用保存值。
  const [saved, setSaved] = React.useState<PlatformConfigView | null>(null);
  const { t } = useLang();

  React.useEffect(() => {
    if (!open) {
      setText("");
      setProgress(null);
      setToken("");
      return;
    }
    setSaved(null);
    fetchPlatformConfig(competitionId)
      .then((view) => {
        if (view.platform === "none" || view.platform === "ctfplus") return;
        setSaved(view);
        setPlatform(view.platform);
        setBaseUrl(view.base_url);
      })
      .catch(() => {
        // 未绑定/后端旧版本：保持手填模式即可。
      });
  }, [open, competitionId]);

  async function importJson() {
    let items: ImportItem[];
    try {
      items = parseImport(text, t);
    } catch (error) {
      toast.error(t("im.toast.jsonFailed"), {
        description: error instanceof Error ? error.message : String(error),
      });
      return;
    }
    setImporting(true);
    setProgress({ done: 0, total: items.length });
    let succeeded = 0;
    const failures: string[] = [];
    for (let index = 0; index < items.length; index += 1) {
      const item = items[index];
      try {
        const body: ChallengeUpsert = {
          competition_id: competitionId,
          ...item,
          initial_status: startPaused ? "stopped" : "active",
        };
        await createChallenge(body);
        succeeded += 1;
      } catch (error) {
        failures.push(
          `${item.title}: ${error instanceof Error ? error.message : String(error)}`,
        );
      }
      setProgress({ done: index + 1, total: items.length });
    }
    setImporting(false);
    if (succeeded && !failures.length) {
      toast.success(t("im.toast.done", { n: succeeded }));
      onOpenChange(false);
      onSaved();
    } else if (succeeded) {
      toast.warning(t("im.toast.partial", { s: succeeded, total: items.length }), {
        description: failures.slice(0, 3).join("；"),
      });
      onOpenChange(false);
      onSaved();
    } else {
      toast.error(t("im.toast.failed"), { description: failures.slice(0, 3).join("；") });
    }
  }

  async function importPlatform() {
    const url = baseUrl.trim();
    // 地址留空 + 已绑定平台 = 直接用保存的绑定；否则必须手填合法地址。
    if (!url && !saved) {
      toast.error(t("im.err.url"));
      return;
    }
    if (url && !url.startsWith("http://") && !url.startsWith("https://")) {
      toast.error(t("im.err.url"));
      return;
    }
    const cappedLimit = Math.min(100, Math.max(1, Math.round(Number(limit)) || 50));
    setImporting(true);
    try {
      const result = await importFromPlatform(competitionId, {
        platform,
        base_url: url.replace(/\/+$/, ""),
        // 掩码哨兵 "***"：后端原样收到即回退到赛事保存的 token。
        token: token.trim() || "***",
        limit: cappedLimit,
        start_paused: startPaused,
        skip_existing: true,
        update_existing: updateExisting,
      });
      const changedCount = result.imported_count + (result.updated_count ?? 0);
      if (changedCount > 0 || (result.skipped_count ?? 0) > 0) {
        toast.success(summarizeImport(result, t), {
          description: result.errors.length
            ? result.errors.slice(0, 2).map((e) => `${e.title}: ${e.detail}`).join("；")
            : changedCount > 0
              ? t("im.toast.platformOk.desc")
              : undefined,
        });
        onOpenChange(false);
        onSaved();
      } else {
        toast.warning(t("im.toast.none"), {
          description: result.errors.length
            ? result.errors.slice(0, 3).map((e) => `${e.title}: ${e.detail}`).join("；")
            : t("im.toast.none.desc"),
        });
      }
    } catch (err) {
      toast.error(t("im.toast.platformFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setImporting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !importing && onOpenChange(next)}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="font-mono">{t("im.title")}</DialogTitle>
          <DialogDescription>{t("im.desc")}</DialogDescription>
        </DialogHeader>
        <Tabs value={mode} onValueChange={(value) => setMode(value as "json" | "platform")}>
          <TabsList className="w-full">
            <TabsTrigger value="platform" className="flex-1 font-mono text-xs">{t("im.tab.platform")}</TabsTrigger>
            <TabsTrigger value="json" className="flex-1 font-mono text-xs">{t("im.tab.json")}</TabsTrigger>
          </TabsList>

          <TabsContent value="platform" className="space-y-3 pt-2">
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1.5">
                <Label>{t("im.platformType")}</Label>
                <select
                  value={platform}
                  onChange={(event) => setPlatform(event.target.value as "ctfd" | "gzctf")}
                  className="h-9 w-full rounded-md border border-border bg-background px-2 font-mono text-xs"
                >
                  <option value="ctfd">{t("im.platform.ctfd")}</option>
                  <option value="gzctf">{t("im.platform.gzctf")}</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="import-limit">{t("im.limit")}</Label>
                <Input
                  id="import-limit"
                  type="number"
                  min={1}
                  max={100}
                  value={limit}
                  onChange={(event) => setLimit(event.target.value)}
                  className="font-mono text-xs"
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="import-base-url">{t("im.baseUrl")}</Label>
              <Input
                id="import-base-url"
                value={baseUrl}
                onChange={(event) => setBaseUrl(event.target.value)}
                placeholder="https://ctf.example.com"
                className="font-mono text-xs"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="import-token">{t("im.token")}</Label>
              <Input
                id="import-token"
                type="password"
                value={token}
                onChange={(event) => setToken(event.target.value)}
                placeholder={t("im.token.placeholder")}
                className="font-mono text-xs"
              />
              <p className="text-[12px] text-muted-foreground/70">
                {t("im.token.hintPre")}
                <code className="font-mono">Token xxx</code>
                {t("im.token.hintPost")}
              </p>
            </div>
          </TabsContent>

          <TabsContent value="json" className="space-y-2 pt-2">
            <div className="flex items-center justify-between">
              <Label htmlFor="import-json">{t("im.json")}</Label>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 font-mono text-xs"
                onClick={() => setText(SAMPLE)}
              >
                <Wand2 className="size-3.5" />
                {t("im.sample")}
              </Button>
            </div>
            <Textarea
              id="import-json"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={SAMPLE}
              className="min-h-44 font-mono text-xs"
              disabled={importing}
            />
          </TabsContent>
        </Tabs>

        <div className="space-y-2">
          <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground select-none">
            <input
              type="checkbox"
              checked={startPaused}
              onChange={(event) => setStartPaused(event.target.checked)}
              disabled={importing}
              className="size-3.5 accent-primary"
            />
            <span>{t("imp.startPaused")}</span>
          </label>
          {mode === "platform" && (
            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-xs text-muted-foreground select-none">
              <input
                type="checkbox"
                checked={updateExisting}
                onChange={(event) => setUpdateExisting(event.target.checked)}
                disabled={importing}
                className="size-3.5 accent-primary"
              />
              <span>{t("imp.updateExisting")}</span>
            </label>
          )}
        </div>

        <DialogFooter className="gap-2">
          {progress && mode === "json" && (
            <span className="mr-auto font-mono text-xs text-muted-foreground">
              {progress.done}/{progress.total}
            </span>
          )}
          {importing && mode === "platform" && (
            <span className="mr-auto font-mono text-xs text-muted-foreground">
              {t("im.pulling")}
            </span>
          )}
          <Button
            variant="outline"
            onClick={() => onOpenChange(false)}
            disabled={importing}
          >
            {t("c.cancel")}
          </Button>
          {mode === "json" ? (
            <Button onClick={importJson} disabled={importing || !text.trim()}>
              {importing ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <FileUp className="size-4" />
              )}
              {t("im.btn.start")}
            </Button>
          ) : (
            <Button onClick={importPlatform} disabled={importing || (!baseUrl.trim() && !saved)}>
              {importing ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <CloudDownload className="size-4" />
              )}
              {t("im.btn.pull")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
