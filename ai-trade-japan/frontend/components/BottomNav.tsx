"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChartIcon, HomeIcon, RadarIcon, StarIcon, WalletIcon } from "./Icons";

const TABS = [
  { href: "/", label: "ホーム", Icon: HomeIcon, id: "home" },
  { href: "/screening", label: "AI銘柄選定", Icon: RadarIcon, id: "screening" },
  { href: "/analysis", label: "AI売買分析", Icon: ChartIcon, id: "analysis" },
  { href: "/watchlist", label: "ウォッチ", Icon: StarIcon, id: "watchlist" },
  { href: "/portfolio", label: "資産・履歴", Icon: WalletIcon, id: "portfolio" },
];

export function BottomNav() {
  const path = usePathname();
  if (path.startsWith("/excel-addin")) return null; // Excel の作業ウィンドウでは出さない
  return (
    <nav aria-label="メインメニュー" className="fixed inset-x-0 bottom-0 z-40 px-3 pb-[calc(8px+env(safe-area-inset-bottom))]">
      <ul className="glass-strong mx-auto grid max-w-xl grid-cols-5 rounded-[28px] p-1.5 shadow-[0_18px_40px_-12px_rgba(0,0,0,0.85)]">
        {TABS.map(({ href, label, Icon, id }) => {
          const active = href === "/" ? path === "/" : path.startsWith(href);
          return (
            <li key={href}>
              <Link
                href={href}
                data-testid={`tab-${id}`}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-[58px] flex-col items-center justify-center gap-0.5 rounded-[22px] text-[11px] font-semibold tracking-tight transition ${active ? "bg-gradient-to-b from-[#d9b45f]/25 to-[#d9b45f]/5 text-gold" : "text-ink-muted"}`}
              >
                <Icon className={`h-6 w-6 ${active ? "drop-shadow-[0_0_8px_rgba(217,180,95,0.6)]" : ""}`} />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
