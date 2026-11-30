"use client";

import * as React from "react";
import { toast } from "sonner";
import { Loader2, Wrench } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import { useLang } from "@/lib/i18n";
import { kbPayload } from "@/lib/zorvyn";

/** 常用漏洞类型别名墙（与 server 端 PAYLOAD_ALIASES 对齐的高频子集）。 */
const QUICK_PICKS = ["sql", "ssti", "rce", "deser", "ssrf", "xxe", "upload", "jwt", "proto", "xss"];

/** Payload 速查：PAYLOAD-CHEATSHEET 按节取正文（/kb/payload）。 */
export function PayloadLookup() {
  const [vuln, setVuln] = React.useState("");
  const [result, setResult] = React.useState<Awaited<ReturnType<typeof kbPayload>> | null>(null);
  const [loading, setLoading] = React.useState(false);
  const { t } = useLang();

  async function lookup(key: string) {
    const target = key.trim();
    if (!target || loading) return;
    setLoading(true);
    setVuln(target);
    try {
      const outcome = await kbPayload(target);
      setResult(outcome);
    } catch (err) {
      toast.error(t("kn.payload.loadFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card className="glass-card space-y-4 rounded-xl p-6">
      <div>
        <h2 className="section-title flex items-center gap-2 font-mono text-sm font-semibold">
          <Wrench className="size-4" /> {t("kn.tab.payload")}
        </h2>
        <p className="mt-1 text-xs text-muted-foreground">{t("kn.payload.desc")}</p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          lookup(vuln);
        }}
        className="flex gap-2"
      >
        <Input
          value={vuln}
          onChange={(e) => setVuln(e.target.value)}
          placeholder={t("kn.payload.placeholder")}
          className="font-mono text-xs"
        />
        <Button type="submit" size="sm" disabled={loading || !vuln.trim()}>
          {loading ? <Loader2 className="size-4 animate-spin" /> : <Wrench className="size-4" />}
        </Button>
      </form>

      <div className="flex flex-wrap gap-1.5">
        {QUICK_PICKS.map((pick) => (
          <button
            key={pick}
            type="button"
            onClick={() => lookup(pick)}
            className={cn(
              "rounded-full border px-3 py-1 font-mono text-xs transition-colors",
              vuln === pick
                ? "border-primary/60 bg-primary/15 text-primary"
                : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
            )}
          >
            {pick}
          </button>
        ))}
      </div>

      {result === null ? null : result.found ? (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="outline" className="border-primary/40 font-mono text-[11px] text-primary">
              {result.title}
            </Badge>
            <span className="font-mono text-[11px] text-muted-foreground/60">{result.source}</span>
          </div>
          <pre className="max-h-96 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-border/70 bg-muted/10 p-3 font-mono text-[12px] leading-relaxed text-muted-foreground">
            {result.content}
          </pre>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-xs text-muted-foreground">
            {t("kn.payload.notFound")}
          </p>
          <div className="flex flex-wrap gap-1.5">
            {(result.available ?? []).map((name) => (
              <button
                key={name}
                type="button"
                onClick={() => lookup(name)}
                className="rounded-full border border-border px-2.5 py-0.5 font-mono text-[11px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
              >
                {name}
              </button>
            ))}
          </div>
        </div>
      )}
    </Card>
  );
}
