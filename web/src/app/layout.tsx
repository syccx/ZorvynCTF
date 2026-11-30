import type { Metadata } from "next";
// Local woff2 copies of Geist / Geist Mono: next/font/google would hit the
// network on first compile, which breaks offline (断网) sessions.
import localFont from "next/font/local";
import { Toaster } from "@/components/ui/sonner";
import { SwrProvider } from "@/components/providers/swr-provider";
import { LanguageProvider } from "@/lib/i18n";
import { AuthGate } from "@/components/auth-gate";
import { CommandPalette } from "@/components/command-palette";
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
  title: "Zorvyn CTF 操作台",
  description: "Zorvyn — AI 多智能体 CTF 攻坚控制台",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" className="dark" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('zorvyn-theme');if(t==='light'){document.documentElement.classList.remove('dark');}else{document.documentElement.classList.add('dark');}}catch(e){}})();`,
          }}
        />
      </head>
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        <div className="flex min-h-screen">
          <SwrProvider>
            <LanguageProvider>
              <AuthGate>
                <CommandPalette />
                <Sidebar />
                <div className="flex min-w-0 flex-1 flex-col">
                  <Topbar />
                  <main className="min-w-0 flex-1 p-4 sm:p-6 lg:p-8">{children}</main>
                </div>
              </AuthGate>
            </LanguageProvider>
          </SwrProvider>
        </div>
        <Toaster position="top-center" richColors />
      </body>
    </html>
  );
}
