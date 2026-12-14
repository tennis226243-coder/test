import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import type { ReactNode } from "react";
import { AppProvider } from "@/components/AppContext";
import { BottomNav } from "@/components/BottomNav";
import { Header } from "@/components/Header";
import { StaticBanner } from "@/components/StaticBanner";
import "./globals.css";

const BASE = process.env.NEXT_PUBLIC_BASE_PATH ?? ""; // 閲覧専用版（GitHub Pages）の公開先のパス

// 数字・英字用（ビルド時に取り込み、実行時に外部へは接続しない）。日本語は端末のフォント
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "AI TRADE JAPAN",
  description: "日本株デイトレード支援（自動発注は行いません）",
  manifest: `${BASE}/manifest.webmanifest`,
  appleWebApp: { capable: true, title: "AI TRADE", statusBarStyle: "black-translucent" },
  icons: { icon: `${BASE}/icon.svg`, apple: `${BASE}/icon-192.png` },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#04060c",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ja" className={inter.variable}>
      <body className="min-h-screen font-sans antialiased">
        <AppProvider>
          <Header />
          <StaticBanner />
          <main className="mx-auto max-w-xl px-4 pb-[calc(104px+env(safe-area-inset-bottom))] pt-3">{children}</main>
          <BottomNav />
        </AppProvider>
      </body>
    </html>
  );
}
