import type { CairnEvent } from "@/lib/cairn";
import type { DictKey } from "@/lib/i18n";

export interface EventKindMeta {
  label: string;
  dot: string;
}

/** i18n keys for event-kind labels, keyed by server event kind. */
const EVENT_KIND_LABELS: Record<string, DictKey> = {
  "competition.created": "ev.competition.created",
  "competition.updated": "ev.competition.updated",
  "competition.deleted": "ev.competition.deleted",
  "challenge.created": "ev.challenge.created",
  "challenge.updated": "ev.challenge.updated",
  "challenge.deleted": "ev.challenge.deleted",
  "challenge.status_changed": "ev.challenge.status_changed",
  "challenge.restarted": "ev.challenge.restarted",
  "challenge.flag_recorded": "ev.challenge.flag_recorded",
  "challenge.imported": "ev.challenge.imported",
  "competition.platform_updated": "ev.competition.platform_updated",
  "platform.submitted": "ev.platform.submitted",
  "writeup.generating": "ev.writeup.generating",
  "writeup.generated": "ev.writeup.generated",
  "attachment.created": "ev.attachment.created",
  "attachment.deleted": "ev.attachment.deleted",
  "task.usage": "ev.task.usage",
  "project.created": "ev.project.created",
  "project.status_changed": "ev.project.status_changed",
  "project.completed": "ev.project.completed",
  "project.reopened": "ev.project.reopened",
  "project.stagnant": "ev.project.stagnant",
  "project.deleted": "ev.project.deleted",
  "intent.created": "ev.intent.created",
  "intent.concluded": "ev.intent.concluded",
  "hint.created": "ev.hint.created",
  "task.dispatched": "ev.task.dispatched",
  "task.finished": "ev.task.finished",
  "task.output": "ev.task.output",
  "config.updated": "ev.config.updated",
};

/** Activity-feed presentation metadata (dot color), keyed by server event kind. */
export const EVENT_KIND_META: Record<string, EventKindMeta> = {
  "competition.created": { label: "", dot: "bg-warning" },
  "competition.updated": { label: "", dot: "bg-warning" },
  "competition.deleted": { label: "", dot: "bg-warning" },
  "challenge.created": { label: "", dot: "bg-accent" },
  "challenge.updated": { label: "", dot: "bg-accent" },
  "challenge.deleted": { label: "", dot: "bg-accent" },
  "challenge.status_changed": { label: "", dot: "bg-accent" },
  "challenge.restarted": { label: "", dot: "bg-accent" },
  "challenge.flag_recorded": { label: "", dot: "bg-success" },
  "writeup.generating": { label: "", dot: "bg-primary animate-pulse" },
  "attachment.created": { label: "", dot: "bg-accent" },
  "attachment.deleted": { label: "", dot: "bg-muted-foreground" },
  "challenge.imported": { label: "", dot: "bg-accent" },
  "competition.platform_updated": { label: "", dot: "bg-warning" },
  "platform.submitted": { label: "", dot: "bg-success" },
  "task.usage": { label: "", dot: "bg-primary/70" },
  "writeup.generated": { label: "", dot: "bg-success animate-pulse" },
  "project.created": { label: "", dot: "bg-primary" },
  "project.status_changed": { label: "", dot: "bg-primary" },
  "project.completed": { label: "", dot: "bg-success" },
  "project.reopened": { label: "", dot: "bg-primary" },
  "project.stagnant": { label: "", dot: "bg-destructive animate-pulse" },
  "project.deleted": { label: "", dot: "bg-primary" },
  "intent.created": { label: "", dot: "bg-muted-foreground" },
  "intent.concluded": { label: "", dot: "bg-primary/70" },
  "hint.created": { label: "", dot: "bg-accent/70" },
  "task.dispatched": { label: "", dot: "bg-primary animate-pulse" },
  "task.finished": { label: "", dot: "bg-success/80" },
  "task.output": { label: "", dot: "bg-primary/40" },
  "config.updated": { label: "", dot: "bg-muted-foreground" },
};

/** Dictionary key for an event kind's label, or null when unknown. */
export function eventLabelKey(kind: string): DictKey | null {
  return EVENT_KIND_LABELS[kind] ?? null;
}

export function eventDot(kind: string): string {
  return EVENT_KIND_META[kind]?.dot ?? "bg-muted-foreground";
}

type Translate = (key: DictKey, params?: Record<string, string | number>) => string;

/** One-line human summary for the activity feed. */
export function eventSummary(event: CairnEvent, t: Translate): string {
  const payload = event.payload ?? {};
  switch (event.kind) {
    case "competition.created":
    case "competition.updated":
      return String(payload.name ?? "");
    case "challenge.created":
    case "challenge.deleted":
    case "challenge.updated":
      return String(payload.title ?? "");
    case "challenge.status_changed":
      return payload.to === "stopped" ? t("ev.status.paused") : t("ev.status.resumed");
    case "challenge.flag_recorded": {
      const result = payload.result ?? "pending";
      return result === "correct"
        ? t("ev.flag.correct")
        : result === "wrong"
          ? t("ev.flag.wrong")
          : t("ev.flag.pending");
    }
    case "attachment.created":
      return `${payload.filename ?? ""}（${payload.size != null ? `${Math.max(1, Math.round(Number(payload.size) / 1024))} KB` : "?"}）`;
    case "task.usage": {
      const input = Number(payload.input_tokens ?? 0);
      const output = Number(payload.output_tokens ?? 0);
      if (!input && !output) return "";
      return `${payload.task ?? "task"} · in ${input.toLocaleString()} / out ${output.toLocaleString()} tokens`;
    }
    case "writeup.generated":
      return payload.generated_by === "llm"
        ? t("ev.writeup.ai", { model: String(payload.model ?? "") })
        : t("ev.writeup.auto");
    case "project.status_changed":
      return `${payload.from} → ${payload.to}`;
    case "project.stagnant":
      return t("ev.stagnant.summary", {
        minutes: String(payload.minutes_idle ?? "?"),
        intents: String(payload.open_intents ?? "?"),
      });
    case "project.completed":
      return String(payload.description ?? "").slice(0, 80);
    case "hint.created":
      return `by ${payload.creator ?? "human"}`;
    case "task.dispatched":
      return `${payload.task_type ?? "task"} · ${payload.worker ?? ""}`;
    case "task.finished": {
      const outcome = payload.outcome ? ` · ${payload.outcome}` : "";
      return `${payload.task_type ?? "task"} · ${payload.worker ?? ""}${outcome}`;
    }
    case "task.output": {
      const text = String(payload.text ?? "");
      return text ? text.slice(0, 80) : "";
    }
    case "intent.concluded":
      return payload.fact_id ? `→ ${payload.fact_id}` : "";
    case "config.updated":
      return String(payload.section ?? "");
    default:
      return "";
  }
}

export interface RunningTaskInfo {
  key: string;
  project_id: string | null;
  task_type: string;
  worker: string;
  since: string;
}

/**
 * Derive currently-running agent tasks by pairing task.dispatched with
 * task.finished events — the dispatcher reports both through /events.
 */
export function deriveRunningTasks(events: CairnEvent[]): RunningTaskInfo[] {
  const running = new Map<string, RunningTaskInfo>();
  for (const event of events) {
    const payload = event.payload ?? {};
    const taskType = String(payload.task_type ?? "");
    const worker = String(payload.worker ?? "");
    if (!taskType || !worker || !event.project_id) continue;
    const key = `${event.project_id}:${taskType}:${worker}`;
    if (event.kind === "task.dispatched") {
      running.set(key, {
        key,
        project_id: event.project_id,
        task_type: taskType,
        worker,
        since: event.created_at,
      });
    } else if (event.kind === "task.finished") {
      running.delete(key);
    }
  }
  return [...running.values()];
}

/**
 * project.stagnant 事件在「解除信号」出现前一直算停滞中（服务端同一停滞期只发一次）。
 * 注意：watchdog 注入的 hint（creator === "stagnation-watchdog"）不是真实进展——
 * 它与 project.stagnant 毫秒级先后落库，若不当解除信号，停滞标记会瞬间自清，
 * 仪表盘「停滞中」统计恒为 0。只有真实的新 Fact（intent.concluded）、人工/其他
 * 来源的 hint、或项目状态变化才解除。
 */
export function deriveStagnantProjects(events: CairnEvent[]): Set<string> {
  const stagnant = new Set<string>();
  for (const event of events) {
    if (!event.project_id) continue;
    if (event.kind === "project.stagnant") {
      stagnant.add(event.project_id);
    } else if (
      event.kind === "intent.concluded" ||
      (event.kind === "hint.created" &&
        (event.payload as { creator?: string } | null)?.creator !== "stagnation-watchdog") ||
      event.kind === "project.reopened" ||
      event.kind === "project.completed" ||
      event.kind === "project.status_changed"
    ) {
      stagnant.delete(event.project_id);
    }
  }
  return stagnant;
}

/** "3m" / "1h 24m" style elapsed time between an ISO-ish stamp and now. */
export function elapsedSince(stamp: string, now = Date.now()): string {
  const then = Date.parse(stamp.endsWith("Z") ? stamp : `${stamp}Z`);
  if (Number.isNaN(then)) return "";
  const seconds = Math.max(0, Math.floor((now - then) / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ${minutes % 60}m`;
  return `${Math.floor(hours / 24)}d ${hours % 24}h`;
}

/** "14:32" local clock part of a server stamp. */
export function clockOf(stamp: string): string {
  const date = new Date(stamp.endsWith("Z") ? stamp : `${stamp}Z`);
  if (Number.isNaN(date.getTime())) return stamp;
  return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
