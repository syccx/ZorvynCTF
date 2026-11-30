"use client";

import * as React from "react";
import { toast } from "sonner";
import { Ban, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerHeader,
  DrawerTitle,
} from "@/components/ui/drawer";
import type { SelectedEntity } from "@/components/challenges/attack-graph";
import { IntentProcessTrail } from "@/components/challenges/intent-process-trail";
import { createHint } from "@/lib/zorvyn";
import { clockOf } from "@/lib/events";
import { useLang } from "@/lib/i18n";

interface NodeDetailDrawerProps {
  selected: SelectedEntity | null;
  projectId: string | null;
  onClose: () => void;
  onHintInjected?: () => void;
}

export const NodeDetailDrawer = React.memo(function NodeDetailDrawer({
  selected,
  projectId,
  onClose,
  onHintInjected,
}: NodeDetailDrawerProps) {
  const { t } = useLang();
  const [pruning, setPruning] = React.useState(false);

  const canMarkDeadEnd =
    Boolean(projectId) &&
    selected !== null &&
    !(selected.kind === "fact" && (selected.data.id === "origin" || selected.data.id === "goal"));

  async function markDeadEnd() {
    if (!projectId || !selected) return;
    setPruning(true);
    try {
      const label = selected.kind === "fact" ? `事实 ${selected.data.id}` : `意图 ${selected.data.id}`;
      const summary = selected.data.description.replace(/\s+/g, " ").trim().slice(0, 140);
      await createHint(
        projectId,
        `[操作员剪枝] 请将${label}标记为死路，不要继续沿此分支展开探索（摘要：${summary}）。请转向其他尚未验证的攻击面。`,
        "human",
      );
      toast.success(t("cd.drawer.deadEndDone"));
      onHintInjected?.();
    } catch (err) {
      toast.error(t("cd.hints.injectFailed"), {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setPruning(false);
    }
  }

  return (
    <Drawer
      open={selected !== null}
      onOpenChange={(open) => !open && onClose()}
      direction="right"
    >
      <DrawerContent className="w-full max-w-md overflow-y-auto p-0">
        {selected && (
          <>
            <DrawerHeader className="px-6 pt-6">
              <DrawerTitle className="font-mono">
                {selected.kind === "fact"
                  ? t("cd.drawer.fact", { id: selected.data.id })
                  : t("cd.drawer.intent", { id: selected.data.id })}
              </DrawerTitle>
              <DrawerDescription>
                {selected.kind === "fact"
                  ? t("cd.drawer.factDesc")
                  : t("cd.drawer.intentDesc")}
              </DrawerDescription>
            </DrawerHeader>
            <div className="space-y-4 px-6 pb-8">
              <div className="rounded-lg border border-border/60 bg-background/40 p-3">
                <p className="whitespace-pre-wrap font-mono text-xs leading-relaxed">
                  {selected.data.description}
                </p>
              </div>
              {canMarkDeadEnd && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={pruning}
                  onClick={() => void markDeadEnd()}
                  className="w-full border-amber-500/40 bg-amber-500/10 font-mono text-xs text-amber-300 hover:bg-amber-500/20"
                >
                  {pruning ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Ban className="size-3.5" />
                  )}
                  {t("cd.drawer.markDeadEnd")}
                </Button>
              )}
              {selected.kind === "intent" && (
                <div className="space-y-1 font-mono text-[12px] text-muted-foreground">
                  <div>from: {selected.data.from.join(", ")}</div>
                  <div>to: {selected.data.to ?? t("cd.drawer.unconcluded")}</div>
                  <div>creator: {selected.data.creator}</div>
                  <div>
                    worker:{" "}
                    {selected.data.worker
                      ? `${selected.data.worker}${!selected.data.concluded_at ? t("cd.drawer.running") : ""}`
                      : t("cd.drawer.unclaimed")}
                  </div>
                  <div>created: {clockOf(selected.data.created_at)}</div>
                  {selected.data.concluded_at && (
                    <div>concluded: {clockOf(selected.data.concluded_at)}</div>
                  )}
                </div>
              )}
              {selected.kind === "intent" && projectId && (
                <div className="space-y-2">
                  <p className="font-mono text-[11px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    {t("cd.drawer.process")}
                  </p>
                  <p className="text-[11px] text-muted-foreground/80">
                    {t("cd.drawer.processDesc")}
                  </p>
                  <IntentProcessTrail
                    projectId={projectId}
                    intentId={selected.data.id}
                    windowStart={selected.data.dispatched_at ?? null}
                    windowEnd={selected.data.concluded_at ?? null}
                  />
                </div>
              )}
            </div>
          </>
        )}
      </DrawerContent>
    </Drawer>
  );
});
