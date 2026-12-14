"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useApp } from "./AppContext";
import { DataStatusBadge } from "./DataStatusBadge";
import { BellIcon, GearIcon } from "./Icons";

export function Header() {
  const { status } = useApp();
  const path = usePathname();
  if (path.startsWith("/excel-addin")) return null; // Excel の作業ウィンドウでは出さない
  const unread = status?.unread ?? 0;
  return (
    <header className="sticky top-0 z-40 border-b border-white/[0.06] bg-[#04060c]/75 backdrop-blur-xl pt-[env(safe-area-inset-top)]">
      <div className="mx-auto flex max-w-xl items-center justify-between gap-2 px-4 py-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <Link href="/" aria-label="AI TRADE JAPAN ホーム" className="btn-gold grid h-9 w-9 shrink-0 place-items-center rounded-xl text-[13px] font-black tracking-tight">
            AT
          </Link>
          <div className="min-w-0">
            <Link href="/" className="block whitespace-nowrap text-[14px] font-extrabold leading-tight tracking-[0.14em] text-ink">
              AI TRADE <span className="text-gold-grad">JAPAN</span>
            </Link>
            <DataStatusBadge status={status} />
          </div>
        </div>
        <div className="flex items-center gap-1">
          <Link href="/notifications" aria-label="通知" data-testid="nav-notifications" className="relative grid h-11 w-11 place-items-center rounded-2xl text-ink-muted transition hover:text-ink active:bg-white/5">
            <BellIcon />
            {unread > 0 && (
              <span data-testid="unread" className="absolute right-1.5 top-1.5 min-w-[18px] rounded-full bg-up px-1 text-center text-xs font-bold leading-[18px] text-white">
                {unread > 99 ? "99+" : unread}
              </span>
            )}
          </Link>
          <Link href="/settings" aria-label="設定" data-testid="nav-settings" className="grid h-11 w-11 place-items-center rounded-2xl text-ink-muted transition hover:text-ink active:bg-white/5">
            <GearIcon />
          </Link>
        </div>
      </div>
    </header>
  );
}
