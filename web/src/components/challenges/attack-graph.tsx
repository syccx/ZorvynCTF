"use client";

import * as React from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Panel,
  Position,
  ReactFlow,
  type Edge,
  type Node as FlowNode,
  type NodeMouseHandler,
  type NodeProps,
} from "@xyflow/react";
import dagre from "@dagrejs/dagre";
import {
  Brain,
  CheckCircle2,
  CircleDashed,
  Loader2,
  Map as MapIcon,
  Trophy,
  Zap,
  type LucideIcon,
} from "lucide-react";
import "@xyflow/react/dist/style.css";
import { cn } from "@/lib/utils";
import type { ZorvynIntent, Fact } from "@/lib/zorvyn";
import { useLang, type DictKey } from "@/lib/i18n";

/** Which graph entity a drawer should display. */
export type SelectedEntity =
  | { kind: "fact"; data: Fact }
  | { kind: "intent"; data: ZorvynIntent };

type IntentState = "pending" | "running" | "concluded";

type FactData = { id: string; description: string };
type IntentData = { id: string; state: IntentState; worker: string | null; reachedGoal: boolean };
type FactFlowNode = FlowNode<FactData, "fact">;
type IntentFlowNode = FlowNode<IntentData, "intent">;

function intentState(intent: ZorvynIntent): IntentState {
  if (intent.concluded_at && intent.to) return "concluded";
  if (intent.worker) return "running";
  return "pending";
}

const FACT_WIDTH = 240;
const FACT_HEIGHT = 84;
const INTENT_WIDTH = 156;
const INTENT_HEIGHT = 46;

function layoutGraph(nodes: FlowNode[], edges: Edge[]): FlowNode[] {
  const graph = new dagre.graphlib.Graph();
  graph.setGraph({ rankdir: "LR", nodesep: 42, ranksep: 92, marginx: 28, marginy: 28 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const node of nodes) {
    const size =
      node.type === "intent"
        ? { width: INTENT_WIDTH, height: INTENT_HEIGHT }
        : { width: FACT_WIDTH, height: FACT_HEIGHT };
    graph.setNode(node.id, size);
  }
  for (const edge of edges) graph.setEdge(edge.source, edge.target);
  dagre.layout(graph);
  return nodes.map((node) => {
    const position = graph.node(node.id);
    return {
      ...node,
      position: { x: position.x - position.width / 2, y: position.y - position.height / 2 },
    };
  });
}

function factKind(id: string): "origin" | "goal" | "fact" {
  if (id === "origin") return "origin";
  if (id === "goal") return "goal";
  return "fact";
}

type FactVisual = {
  icon: LucideIcon;
  labelKey: DictKey;
  frame: string;
  iconBox: string;
  glow: string;
};

const FACT_VISUALS: Record<"origin" | "goal" | "fact", FactVisual> = {
  origin: {
    icon: Zap,
    labelKey: "graph.node.origin",
    frame: "border-primary/50 bg-primary/10",
    iconBox: "border-primary/50 bg-primary/15 text-primary",
    glow: "",
  },
  goal: {
    icon: Trophy,
    labelKey: "graph.node.goal",
    frame: "border-success/60 bg-success/10",
    iconBox: "border-success/50 bg-success/15 text-success",
    glow: "",
  },
  fact: {
    icon: Brain,
    labelKey: "graph.node.fact",
    frame: "border-border/70 bg-muted/40",
    iconBox: "border-border/60 bg-muted/70 text-muted-foreground",
    glow: "",
  },
};

const INTENT_VISUALS: Record<IntentState, { frame: string; icon: LucideIcon; spin?: boolean }> = {
  pending: {
    frame: "border-dashed border-border/80 bg-muted/30 text-muted-foreground",
    icon: CircleDashed,
  },
  running: {
    frame: "border-primary/70 bg-primary/15 text-primary animate-pulse-glow",
    icon: Loader2,
    spin: true,
  },
  concluded: {
    frame: "border-border bg-background/90 text-foreground/80",
    icon: CheckCircle2,
  },
};

/** Tiny invisible anchor dots — keep edges attaching at the node midpoints. */
function NodeHandles() {
  return (
    <>
      <Handle
        type="target"
        position={Position.Left}
        isConnectable={false}
        className="!size-1.5 !border-0 !bg-transparent"
      />
      <Handle
        type="source"
        position={Position.Right}
        isConnectable={false}
        className="!size-1.5 !border-0 !bg-transparent"
      />
    </>
  );
}

const FactNode = React.memo(function FactNode({ data, selected }: NodeProps<FactFlowNode>) {
  const { t } = useLang();
  const kind = factKind(data.id);
  const visual = FACT_VISUALS[kind];
  const Icon = visual.icon;
  return (
    <div
      className={cn(
        "group rounded-xl border px-3 py-2.5 transition-all duration-300",
        visual.frame,
        visual.glow,
        selected && "ring-2 ring-primary/70",
      )}
      style={{ width: FACT_WIDTH, minHeight: FACT_HEIGHT }}
    >
      <NodeHandles />
      <div className="flex items-center gap-2">
        <span
          className={cn(
            "flex size-5 shrink-0 items-center justify-center rounded-md border",
            visual.iconBox,
          )}
        >
          <Icon className="size-3" />
        </span>
        <span className="truncate font-mono text-[10.5px] font-semibold uppercase tracking-[0.14em] opacity-90">
          {kind === "fact" ? data.id : t(visual.labelKey)}
        </span>
      </div>
      <p className="mt-1.5 line-clamp-3 text-[11px] leading-relaxed text-foreground/85">
        {data.description}
      </p>
    </div>
  );
});

const IntentNode = React.memo(function IntentNode({ data, selected }: NodeProps<IntentFlowNode>) {
  const { t } = useLang();
  const visual = INTENT_VISUALS[data.state];
  const Icon = visual.icon;
  const arrived = data.state === "concluded" && data.reachedGoal;
  return (
    <div
      className={cn(
        "flex items-center justify-center gap-1.5 rounded-full border px-3 font-mono text-[11px] transition-all duration-300",
        arrived
          ? "border-success/70 bg-success/15 text-success"
          : visual.frame,
        selected && "ring-2 ring-primary/70",
      )}
      style={{ width: INTENT_WIDTH, height: INTENT_HEIGHT }}
    >
      <NodeHandles />
      <Icon className={cn("size-3.5 shrink-0", visual.spin && "animate-spin")} />
      <span className="truncate font-semibold">{data.id}</span>
      <span className="shrink-0 text-[10px] opacity-80">
        {arrived
          ? t("graph.state.arrived")
          : data.state === "running"
            ? t("graph.state.running")
            : data.state === "pending"
              ? t("graph.state.pending")
              : t("graph.state.concluded")}
      </span>
    </div>
  );
});

const nodeTypes = { fact: FactNode, intent: IntentNode };
const FIT_VIEW_OPTIONS = { padding: 0.22, maxZoom: 1.05 } as const;
const DEFAULT_EDGE_OPTIONS = { type: "smoothstep" } as const;
const PRO_OPTIONS = { hideAttribution: false } as const;
const MINIMAP_STYLE = {
  border: "1px solid var(--color-border)",
  borderRadius: 10,
  background: "var(--color-background)",
} as const;

function minimapNodeColor(node: FlowNode): string {
  if (node.type === "intent") return "var(--color-muted)";
  const kind = factKind(node.id);
  if (kind === "goal") return "var(--color-success)";
  if (kind === "origin") return "var(--color-primary)";
  return "var(--color-muted-foreground)";
}

function graphSignature(facts: Fact[], intents: ZorvynIntent[], filter: GraphFilter): string {
  const f = facts.map((x) => `${x.id}:${x.description.length}:${x.description.slice(0, 24)}`).join("|");
  const i = intents
    .map((x) => `${x.id}:${x.from.join(",")}:${x.to ?? ""}:${x.worker ?? ""}:${x.concluded_at ?? ""}`)
    .join("|");
  return `${filter}#${f}#${i}`;
}

type GraphFilter = "all" | "active" | "concluded";

const FILTER_KEYS: Record<GraphFilter, DictKey> = {
  all: "cd.filter.all",
  active: "cd.filter.running",
  concluded: "cd.filter.concluded",
};

/** Filter down to a coherent subgraph: keep origin/goal + facts touched by kept intents. */
function filterGraph(
  facts: Fact[],
  intents: ZorvynIntent[],
  filter: GraphFilter,
): { facts: Fact[]; intents: ZorvynIntent[] } {
  if (filter === "all") return { facts, intents };
  const keptIntents = intents.filter((intent) => {
    const state = intentState(intent);
    return filter === "active" ? state !== "concluded" : state === "concluded";
  });
  const touched = new Set(["origin", "goal"]);
  for (const intent of keptIntents) {
    for (const source of intent.from) touched.add(source);
    if (intent.to) touched.add(intent.to);
  }
  return {
    facts: facts.filter((fact) => touched.has(fact.id)),
    intents: keptIntents,
  };
}

interface AttackGraphProps {
  facts: Fact[];
  intents: ZorvynIntent[];
  onNodeClick: (entity: SelectedEntity) => void;
}

export const AttackGraph = React.memo(function AttackGraph({
  facts,
  intents,
  onNodeClick,
}: AttackGraphProps) {
  const { t } = useLang();
  const [filter, setFilter] = React.useState<GraphFilter>("all");
  // 小地图默认关闭：它压在节点上方挡视野，看大图时从右上角按钮唤出。
  const [minimapOpen, setMinimapOpen] = React.useState(false);

  // 按结构签名缓存 dagre.layout，避免 5s/30s 轮询返回新引用却无结构变化时重复布局。
  const sig = graphSignature(facts, intents, filter);
  const layoutCacheRef = React.useRef<{
    sig: string;
    nodes: FlowNode[];
    edges: Edge[];
    idle: boolean;
  } | null>(null);
  const factsRef = React.useRef(facts);
  const intentsRef = React.useRef(intents);
  factsRef.current = facts;
  intentsRef.current = intents;

  const { nodes, edges, idle } = React.useMemo(() => {
    if (layoutCacheRef.current?.sig === sig) {
      return layoutCacheRef.current;
    }
    const { facts: keptFacts, intents: keptIntents } = filterGraph(
      factsRef.current,
      intentsRef.current,
      filter,
    );
    const nextNodes: FlowNode[] = [
      ...keptFacts.map((fact) => ({
        id: fact.id,
        type: "fact" as const,
        position: { x: 0, y: 0 },
        data: { id: fact.id, description: fact.description },
      })),
      ...keptIntents.map((intent) => ({
        id: intent.id,
        type: "intent" as const,
        position: { x: 0, y: 0 },
        data: {
          id: intent.id,
          state: intentState(intent),
          worker: intent.worker,
          reachedGoal: intent.to === "goal",
        },
      })),
    ];
    const nextEdges: Edge[] = [];
    for (const intent of keptIntents) {
      const state = intentState(intent);
      const inputColor =
        state === "running" ? "var(--color-primary)" : "var(--color-border)";
      for (const source of intent.from) {
        nextEdges.push({
          id: `${source}->${intent.id}`,
          source,
          target: intent.id,
          type: "smoothstep",
          animated: state === "running",
          style: {
            stroke: inputColor,
            strokeWidth: state === "running" ? 2 : 1.2,
            strokeDasharray: state === "pending" ? "6 5" : undefined,
          },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 14,
            height: 14,
            color: inputColor,
          },
        });
      }
      if (intent.to) {
        const hitGoal = intent.to === "goal";
        const outputColor = hitGoal
          ? "var(--color-success)"
          : state === "concluded"
            ? "var(--color-muted-foreground)"
            : "var(--color-border)";
        nextEdges.push({
          id: `${intent.id}->${intent.to}`,
          source: intent.id,
          target: intent.to,
          type: "smoothstep",
          animated: state === "running",
          style: {
            stroke: outputColor,
            strokeWidth: hitGoal ? 2.2 : state === "concluded" ? 1.6 : 1.2,
            strokeDasharray: state === "pending" ? "6 5" : undefined,
          },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 14,
            height: 14,
            color: outputColor,
          },
        });
      }
    }
    const computed = {
      sig,
      nodes: layoutGraph(nextNodes, nextEdges),
      edges: nextEdges,
      idle: keptIntents.length === 0,
    };
    layoutCacheRef.current = computed;
    return computed;
  }, [sig, filter]);

  const handleNodeClick: NodeMouseHandler = React.useCallback(
    (_, node) => {
      if (node.type === "fact") {
        const fact = factsRef.current.find((f) => f.id === node.id);
        if (fact) onNodeClick({ kind: "fact", data: fact });
      } else {
        const intent = intentsRef.current.find((i) => i.id === node.id);
        if (intent) onNodeClick({ kind: "intent", data: intent });
      }
    },
    [onNodeClick],
  );

  return (
    <div className="relative h-[560px] w-full overflow-hidden rounded-xl border border-border/60 bg-background/30">
      <ReactFlow
        key={filter}
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={handleNodeClick}
        colorMode="dark"
        fitView
        fitViewOptions={FIT_VIEW_OPTIONS}
        minZoom={0.15}
        nodesDraggable={false}
        defaultEdgeOptions={DEFAULT_EDGE_OPTIONS}
        proOptions={PRO_OPTIONS}
        className="[&_.react-flow__edge-path]:transition-[stroke] [&_.react-flow__handle]:!opacity-100"
      >
        <Background variant={BackgroundVariant.Dots} gap={26} size={1.4} color="var(--color-border)" />
        <Controls position="bottom-left" showInteractive={false} className="!border-border/60 !bg-background/80 !text-muted-foreground [&_button]:!border-border/40 [&_button]:!bg-transparent [&_button:hover]:!bg-muted/60" />
        {minimapOpen && (
          <MiniMap
            position="bottom-right"
            pannable
            zoomable
            maskColor="oklch(0.165 0.012 250 / 0.55)"
            nodeColor={minimapNodeColor}
            nodeStrokeWidth={2}
            style={MINIMAP_STYLE}
          />
        )}
        <Panel position="top-left" className="!m-2">
          <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-border/50 bg-background py-1.5">
            <LegendChip className="border-primary/50 bg-primary/15" label={t("graph.legend.origin")} />
            <LegendChip className="border-success/50 bg-success/15" label={t("graph.legend.goal")} />
            <LegendChip className="border-border bg-muted/60" label={t("graph.legend.fact")} />
            <LegendChip className="border-border bg-muted/40" label={t("graph.legend.pending")} dashed />
            <LegendChip className="border-primary/70 bg-primary/20" label={t("graph.legend.running")} pulse />
          </div>
        </Panel>
        <Panel position="top-right" className="!m-2">
          <div className="flex items-center gap-0.5 rounded-lg border border-border/50 bg-background">
            {(Object.keys(FILTER_KEYS) as GraphFilter[]).map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => setFilter(value)}
                className={cn(
                  "rounded-md px-2 py-1 font-mono text-[11px] transition-colors",
                  filter === value
                    ? "bg-primary/20 text-primary shadow-[inset_0_0_0_1px_var(--color-primary)/50]"
                    : "text-muted-foreground hover:bg-muted/60",
                )}
              >
                {t(FILTER_KEYS[value])}
              </button>
            ))}
            <span className="mx-0.5 h-4 w-px bg-border" aria-hidden />
            <button
              type="button"
              title={t("graph.minimap")}
              aria-label={t("graph.minimap")}
              aria-pressed={minimapOpen}
              onClick={() => setMinimapOpen((open) => !open)}
              className={cn(
                "rounded-md p-1.5 transition-colors",
                minimapOpen
                  ? "bg-primary/20 text-primary"
                  : "text-muted-foreground hover:bg-muted/60",
              )}
            >
              <MapIcon className="size-3.5" />
            </button>
          </div>
        </Panel>
        {idle && (
          <Panel position="top-center" className="!mt-16">
            <div className="rounded-lg border border-dashed border-border/60 bg-background py-2 font-mono text-[12px] text-muted-foreground">
              {t("graph.idle")}
            </div>
          </Panel>
        )}
      </ReactFlow>
    </div>
  );
});

function LegendChip({
  className,
  label,
  dashed,
  pulse,
}: {
  className: string;
  label: string;
  dashed?: boolean;
  pulse?: boolean;
}) {
  return (
    <span className="flex items-center gap-1 font-mono text-[10.5px] text-muted-foreground">
      <span
        className={cn(
          "size-2 rounded-full border",
          className,
          dashed && "border-dashed",
          pulse && "animate-pulse-glow",
        )}
      />
      {label}
    </span>
  );
}
