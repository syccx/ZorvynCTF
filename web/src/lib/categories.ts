import {
  Binary,
  Boxes,
  Bug,
  Globe,
  KeyRound,
  Shapes,
  type LucideIcon,
} from "lucide-react";
import type { ChallengeCategory, ChallengeStatus } from "@/lib/zorvyn";

export interface CategoryMeta {
  label: string;
  icon: LucideIcon;
  /** Badge classes tinted per category. */
  badge: string;
  /** Solid fill color for progress bars. */
  bar: string;
}

export const CATEGORY_META: Record<ChallengeCategory, CategoryMeta> = {
  web: {
    label: "Web",
    icon: Globe,
    badge: "border-sky-400/40 bg-sky-400/10 text-sky-300",
    bar: "bg-sky-400",
  },
  pwn: {
    label: "Pwn",
    icon: Bug,
    badge: "border-red-400/40 bg-red-400/10 text-red-300",
    bar: "bg-red-400",
  },
  crypto: {
    label: "Crypto",
    icon: KeyRound,
    badge: "border-violet-400/40 bg-violet-400/10 text-violet-300",
    bar: "bg-violet-400",
  },
  reverse: {
    label: "Reverse",
    icon: Binary,
    badge: "border-orange-400/40 bg-orange-400/10 text-orange-300",
    bar: "bg-orange-400",
  },
  misc: {
    label: "Misc",
    icon: Shapes,
    badge: "border-slate-400/40 bg-slate-400/10 text-slate-300",
    bar: "bg-slate-400",
  },
  other: {
    label: "Misc",
    icon: Boxes,
    badge: "border-slate-400/40 bg-slate-400/10 text-slate-300",
    bar: "bg-slate-400",
  },
};

export const ALL_CATEGORIES = [
  "web",
  "pwn",
  "crypto",
  "reverse",
  "misc",
  "other",
] as const satisfies ChallengeCategory[];

export const STATUS_META: Record<
  ChallengeStatus,
  { label: string; badge: string }
> = {
  running: { label: "进行中", badge: "border-primary/40 bg-primary/10 text-primary" },
  paused: { label: "已暂停", badge: "border-warning/40 bg-warning/10 text-warning" },
  solved: { label: "已解决", badge: "border-success/40 bg-success/10 text-success" },
};

const CATEGORY_ALIASES: Record<string, ChallengeCategory> = {
  web: "web",
  websecurity: "web",
  pwn: "pwn",
  pwnable: "pwn",
  binary: "pwn",
  binary_exploitation: "pwn",
  crypto: "crypto",
  cryptography: "crypto",
  reverse: "reverse",
  reversing: "reverse",
  rev: "reverse",
  misc: "misc",
  miscellaneous: "misc",
  forensics: "misc",
  osint: "misc",
  other: "other",
};

/** Normalize free-form categories (e.g. from a pasted JSON import) to our enum. */
export function normalizeCategory(raw: unknown): ChallengeCategory {
  if (typeof raw !== "string") return "other";
  return CATEGORY_ALIASES[raw.trim().toLowerCase()] ?? "other";
}
