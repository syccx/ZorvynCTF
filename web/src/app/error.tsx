"use client";

import { AlertOctagon, RotateCcw, Home } from "lucide-react";
import Link from "next/link";
import { useLang } from "@/lib/i18n";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const { t } = useLang();
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center gap-4 p-8">
      <div className="glass-card flex max-w-md flex-col items-center rounded-xl p-10 text-center">
        <AlertOctagon className="size-10 text-destructive/60" />
        <h1 className="mt-4 font-mono text-lg font-bold text-destructive">
          {t("err.title")}
        </h1>
        <p className="mt-2 break-all text-xs text-muted-foreground">
          {error.message || t("err.unknown")}
          {error.digest && (
            <span className="ml-1 font-mono opacity-60">({error.digest})</span>
          )}
        </p>
        <div className="mt-6 flex gap-2">
          <button
            onClick={reset}
            className="inline-flex items-center gap-1.5 rounded-md border border-primary/40 bg-primary/10 px-3 py-1.5 font-mono text-xs text-primary transition-colors hover:bg-primary/20"
          >
            <RotateCcw className="size-3.5" />
            {t("err.retry")}
          </button>
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-md border border-border px-3 py-1.5 font-mono text-xs text-muted-foreground transition-colors hover:text-foreground"
          >
            <Home className="size-3.5" />
            {t("err.home")}
          </Link>
        </div>
      </div>
    </div>
  );
}
