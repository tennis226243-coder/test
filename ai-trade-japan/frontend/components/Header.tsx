"use client";
import Link from "next/link";
import { useApp } from "./AppContext";
import { DataStatusBadge } from "./DataStatusBadge";
import { BellIcon, GearIcon } from "./Icons";

export function Header() {
  const { status } = useApp();
  const unread = status?.unread ?? 0;
  return (
    <header className="sticky top-0 z-40 border-b border-navy-600/60 bg-abyss/90 backdrop-blur pt-[env(safe-area-inset-top)]">
      <div className="mx-auto flex h-14 max-w-xl items-center justify-between px-4">
        <div className="min-w-0">
          <Link href="/" className="block text-[15px] font-extrabold tracking-[0.12em] text-ink">
            AI TRADE <span className="text-gold">JAPAN</span>
          </Link>
          <DataStatusBadge status={status} />
        </div>
        <div className="flex items-center gap-1">
          <Link href="/notifications" aria-label="通知" data-testid="nav-notifications" className="relative grid h-11 w-11 place-items-center rounded-xl text-ink-muted active:bg-navy-700">
            <BellIcon />
            {unread > 0 && (
              <span data-testid="unread" className="absolute right-1.5 top-1.5 min-w-[18px] rounded-full bg-up px-1 text-center text-[10px] font-bold leading-[18px] text-white">
                {unread > 99 ? "99+" : unread}
              </span>
            )}
          </Link>
          <Link href="/settings" aria-label="設定" data-testid="nav-settings" className="grid h-11 w-11 place-items-center rounded-xl text-ink-muted active:bg-navy-700">
            <GearIcon />
          </Link>
        </div>
      </div>
    </header>
  );
}
