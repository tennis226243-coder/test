import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import type { ReactNode } from "react";
import { AppProvider } from "@/components/AppContext";
import { BottomNav } from "@/components/BottomNav";
import { Header } from "@/components/Header";
import "./globals.css";

// 数字・英字用（ビルド時に取り込み、実行時に外部へは接続しない）。日本語は端末のフォント
const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });

export const metadata: Metadata = {
  title: "AI TRADE JAPAN",
  description: "日本株デイトレード支援（自動発注は行いません）",
  manifest: "/manifest.webmanifest",
  appleWebApp: { capable: true, title: "AI TRADE", statusBarStyle: "black-translucent" },
  icons: { icon: "/icon.svg", apple: "/icon-192.png" },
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
          <main className="mx-auto max-w-xl px-4 pb-[calc(104px+env(safe-area-inset-bottom))] pt-3">{children}</main>
          <BottomNav />
        </AppProvider>
      </body>
    </html>
  );
}
