"use client";
import { STATE_TEXT, time } from "@/lib/format";
import type { DataStatus } from "@/lib/types";

const STYLE = {
  realtime: "border-buy/50 text-buy",
  delayed: "border-warn/60 text-warn",
  sample: "border-gold/50 text-gold",
  error: "border-up/60 text-up",
} as const;

const PHASE = { pre: "寄り前", open: "取引中", lunch: "昼休み", closed: "取引終了" } as const;

export function DataStatusBadge({ status, compact = false }: { status: DataStatus | null; compact?: boolean }) {
  if (!status) return null;
  return (
    <div data-testid="data-status" className="flex items-center gap-2 text-[11px]">
      <span className={`rounded-full border px-2 py-0.5 font-semibold ${STYLE[status.state]}`} data-state={status.state}>
        {STATE_TEXT[status.state]}
      </span>
      {!compact && (
        <span className="text-ink-muted">
          {PHASE[status.phase]}・更新 <span data-testid="as-of">{time(status.as_of)}</span>
        </span>
      )}
    </div>
  );
}

/** サンプル・遅延・エラーのときに、最新の実データではないことをはっきり示す帯 */
export function DataNotice({ status }: { status: DataStatus | null }) {
  if (!status || status.state === "realtime") return null;
  const text =
    status.state === "sample"
      ? "サンプルデータを表示しています。実際の株価ではありません。"
      : status.state === "delayed"
        ? `データが遅れています（最終 ${time(status.as_of)}）。最新の値ではありません。`
        : `データを取得できません：${status.message}`;
  return (
    <p data-testid="data-notice" className={`mb-3 rounded-xl px-3 py-2 text-xs ${status.state === "error" ? "bg-up/15 text-up" : "bg-gold/10 text-gold"}`}>
      {text}
    </p>
  );
}
