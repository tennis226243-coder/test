"use client";
import type { ReactNode } from "react";

export function Card({ children, className = "", testId }: { children: ReactNode; className?: string; testId?: string }) {
  return (
    <div data-testid={testId} className={`glass rounded-3xl p-4 ${className}`}>
      {children}
    </div>
  );
}

export function Section({ title, action, children, testId }: { title: string; action?: ReactNode; children: ReactNode; testId?: string }) {
  return (
    <section className="mt-6" data-testid={testId}>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-base font-bold tracking-wide text-ink">
          <span aria-hidden="true" className="h-4 w-1 rounded-full bg-gradient-to-b from-[#f6e3a8] to-[#a7803a]" />
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Loading({ text = "読み込み中…" }: { text?: string }) {
  return (
    <div role="status" className="flex items-center gap-3 py-8 text-ink-muted">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-gold border-t-transparent" />
      {text}
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" data-testid="error" className="rounded-xl border border-up/40 bg-up/10 p-3 text-sm text-ink">
      <p>{message}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-2 min-h-[44px] rounded-lg bg-white/10 px-4 text-sm font-semibold">
          再読み込み
        </button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-3xl border border-dashed border-white/10 bg-white/[0.02] p-5 text-center text-sm text-ink-muted">{children}</p>;
}

export function Button({
  children,
  onClick,
  variant = "primary",
  disabled,
  type = "button",
  testId,
  className = "",
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "ghost" | "danger" | "buy" | "sell";
  disabled?: boolean;
  type?: "button" | "submit";
  testId?: string;
  className?: string;
}) {
  const styles = {
    primary: "btn-gold",
    ghost: "glass text-ink",
    danger: "bg-up/90 text-white",
    buy: "bg-buy text-abyss",
    sell: "bg-sell text-abyss",
  }[variant];
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      data-testid={testId}
      className={`min-h-[48px] rounded-2xl px-5 text-sm font-bold tracking-wide transition active:scale-[0.98] disabled:opacity-40 ${styles} ${className}`}
    >
      {children}
    </button>
  );
}

export function Stat({ label, value, className = "", testId }: { label: string; value: ReactNode; className?: string; testId?: string }) {
  return (
    <div className="min-w-0">
      <p className="text-xs text-ink-muted">{label}</p>
      <p data-testid={testId} className={`break-words text-base font-bold leading-snug tabular-nums ${className}`}>{value}</p>
    </div>
  );
}
