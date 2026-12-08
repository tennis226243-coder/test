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
  return (
    <nav aria-label="メインメニュー" className="fixed inset-x-0 bottom-0 z-40 border-t border-navy-600/70 bg-navy-900/95 backdrop-blur pb-[env(safe-area-inset-bottom)]">
      <ul className="mx-auto grid max-w-xl grid-cols-5">
        {TABS.map(({ href, label, Icon, id }) => {
          const active = href === "/" ? path === "/" : path.startsWith(href);
          return (
            <li key={href}>
              <Link
                href={href}
                data-testid={`tab-${id}`}
                aria-current={active ? "page" : undefined}
                className={`flex min-h-[60px] flex-col items-center justify-center gap-0.5 text-[10px] font-semibold ${active ? "text-gold" : "text-ink-muted"}`}
              >
                <Icon className="h-6 w-6" />
                {label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
