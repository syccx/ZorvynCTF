import type { Metadata } from "next";
// Local woff2 copies of Geist / Geist Mono: next/font/google would hit the
// network on first compile, which breaks offline (断网) sessions.
import localFont from "next/font/local";
import { Toaster } from "@/components/ui/sonner";
import { LanguageProvider } from "@/lib/i18n";
import { Sidebar } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";
import "./globals.css";

const geistSans = localFont({
  src: "./fonts/geist-sans.woff2",
  variable: "--font-geist-sans",
});

const geistMono = localFont({
  src: "./fonts/geist-mono.woff2",
  variable: "--font-geist-mono",
});

export const metadata: Metadata = {
  title: "CairnCTF",
  description: "AI 多智能体 CTF 攻坚控制台 — fork of oritera/Cairn",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" className="dark">
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        <div className="flex min-h-screen">
          <LanguageProvider>
            <Sidebar />
            <div className="flex min-w-0 flex-1 flex-col">
              <Topbar />
              <main className="min-w-0 flex-1 p-6 lg:p-8">{children}</main>
            </div>
          </LanguageProvider>
        </div>
        <Toaster position="top-center" richColors />
      </body>
    </html>
  );
}
