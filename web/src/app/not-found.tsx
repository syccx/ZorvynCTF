"use client";

import Link from "next/link";
import { Ghost, Home } from "lucide-react";
import { useLang } from "@/lib/i18n";

export default function NotFound() {
  const { t } = useLang();
  return (
    <div className="flex min-h-dvh flex-col items-center justify-center gap-4 p-8">
      <div className="glass-card flex max-w-md flex-col items-center rounded-xl p-10 text-center">
        <Ghost className="size-10 text-muted-foreground/40" />
        <h1 className="mt-4 font-mono text-2xl font-bold">404</h1>
        <p className="mt-2 text-xs text-muted-foreground">
          {t("nf.body")}
        </p>
        <Link
          href="/"
          className="mt-6 inline-flex items-center gap-1.5 rounded-md border border-primary/40 bg-primary/10 px-3 py-1.5 font-mono text-xs text-primary transition-colors hover:bg-primary/20"
        >
          <Home className="size-3.5" />
          {t("err.home")}
        </Link>
      </div>
    </div>
  );
}
