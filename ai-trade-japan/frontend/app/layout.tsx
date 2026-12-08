import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { AppProvider } from "@/components/AppContext";
import { BottomNav } from "@/components/BottomNav";
import { Header } from "@/components/Header";
import "./globals.css";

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
  themeColor: "#05070d",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ja">
      <body className="min-h-screen font-sans antialiased">
        <AppProvider>
          <Header />
          <main className="mx-auto max-w-xl px-4 pb-[calc(84px+env(safe-area-inset-bottom))] pt-3">{children}</main>
          <BottomNav />
        </AppProvider>
      </body>
    </html>
  );
}
