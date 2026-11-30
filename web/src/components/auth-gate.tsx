"use client";

import * as React from "react";
import { Loader2, Lock } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useLang } from "@/lib/i18n";

interface AuthStatus {
  auth_required: boolean;
  authenticated: boolean;
}

/**
 * 可选访问口令守卫：服务端未设置 ZORVYN_ACCESS_TOKEN 时零阻塞放行；
 * 开启后若未认证则弹出极简口令解锁层，通过 HttpOnly Cookie 维持会话。
 */
export function AuthGate({ children }: { children: React.ReactNode }) {
  const { t } = useLang();
  const [locked, setLocked] = React.useState(false);
  const [token, setToken] = React.useState("");
  const [submitting, setSubmitting] = React.useState(false);
  const [errorText, setErrorText] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    fetch("/api/zorvyn/auth/status", { cache: "no-store" })
      .then((res) => (res.ok ? (res.json() as Promise<AuthStatus>) : null))
      .then((status) => {
        if (!cancelled && status && status.auth_required && !status.authenticated) {
          setLocked(true);
        }
      })
      .catch(() => {
        // 服务端离线时由各页面自身的离线提示兜底，不卡锁屏。
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function handleUnlock(event: React.FormEvent) {
    event.preventDefault();
    const cleaned = token.trim();
    if (!cleaned) return;
    setSubmitting(true);
    setErrorText(null);
    try {
      const res = await fetch("/api/zorvyn/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token: cleaned }),
      });
      if (!res.ok) {
        setErrorText(t("auth.invalid"));
        return;
      }
      setToken("");
      setLocked(false);
      window.location.reload();
    } catch {
      setErrorText(t("auth.invalid"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      {children}
      {locked && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-background/95 p-4 backdrop-blur-sm">
          <Card className="glass-card w-full max-w-sm rounded-xl p-6">
            <form onSubmit={handleUnlock} className="space-y-4">
              <div className="flex items-center gap-2.5">
                <div className="flex size-9 items-center justify-center rounded-lg border border-primary/30 bg-primary/10">
                  <Lock className="size-4 text-primary" />
                </div>
                <h1 className="font-mono text-base font-bold">{t("auth.title")}</h1>
              </div>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {t("auth.desc")}
              </p>
              <Input
                type="password"
                value={token}
                onChange={(event) => setToken(event.target.value)}
                placeholder={t("auth.placeholder")}
                className="font-mono text-xs"
                autoFocus
                disabled={submitting}
              />
              {errorText && (
                <p className="font-mono text-xs text-destructive">{errorText}</p>
              )}
              <Button
                type="submit"
                className="w-full font-mono text-xs"
                disabled={submitting || !token.trim()}
              >
                {submitting && <Loader2 className="size-3.5 animate-spin" />}
                {t("auth.submit")}
              </Button>
            </form>
          </Card>
        </div>
      )}
    </>
  );
}
