"use client";
import { STATE_TEXT, time } from "@/lib/format";
import type { DataStatus, StockState } from "@/lib/types";

export const STATE_STYLE: Record<StockState, string> = {
  realtime: "border-buy/50 text-buy",
  delayed: "border-warn/60 text-warn",
  daily: "border-warn/60 text-warn",
  eod_minute: "border-warn/60 text-warn",
  sample: "border-gold/50 text-gold",
  stale: "border-up/60 text-up",
  error: "border-up/60 text-up",
  none: "border-white/15 text-ink-muted",
  invalid: "border-up/60 text-up",
  insufficient: "border-white/15 text-ink-muted",
};

const PHASE = { pre: "寄り前", open: "取引中", lunch: "昼休み", closed: "取引終了" } as const;

export function StateChip({ state, testId }: { state: StockState; testId?: string }) {
  return (
    <span
      data-testid={testId}
      data-state={state}
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border bg-black/20 px-2.5 py-0.5 text-xs font-semibold ${STATE_STYLE[state] ?? STATE_STYLE.none}`}
    >
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
      {STATE_TEXT[state] ?? state}
    </span>
  );
}

export function DataStatusBadge({ status, compact = false }: { status: DataStatus | null; compact?: boolean }) {
  if (!status) return null;
  return (
    <div data-testid="data-status" className="mt-1 flex items-center gap-2 text-xs">
      <StateChip state={status.state} />
      {!compact && (
        <span className="truncate whitespace-nowrap text-ink-muted">
          {PHASE[status.phase]} <span data-testid="as-of" className="tabular-nums">{status.as_of ? time(status.as_of) : "—"}</span>
        </span>
      )}
    </div>
  );
}

/** リアルタイム以外のときに、最新の実データではないことをはっきり示す帯 */
export function DataNotice({ status }: { status: DataStatus | null }) {
  if (!status || status.state === "realtime") return null;
  const asOf = status.as_of ? time(status.as_of) : "—";
  const text: Record<DataStatus["state"], string> = {
    realtime: "",
    sample: "サンプル（合成）データを表示しています。実際の株価ではありません。検証専用です。",
    delayed: `遅延データです（データ時刻 ${asOf}）。現在の価格とは異なります。エントリー価格・条件は参考値で、保証されません。`,
    daily: `日足のみのデータです（${asOf}）。当日のデイトレード判定（新規候補）は行いません。`,
    eod_minute: `日次更新の分足データです（データ時刻 ${asOf}）。リアルタイムではありません。過去分析・バックテスト用のため、取引中の新規候補は出しません。`,
    stale: `データが古いため（データ時刻 ${asOf}）、新規の候補を出していません。「株価データ更新」を押してください。`,
    error: `最新のデータを取得できません：${status.message}`,
    none: "まだ株価データを取得していません。「株価データ更新」を押してください。",
  };
  const danger = status.state === "error" || status.state === "stale";
  return (
    <p
      data-testid="data-notice"
      data-state={status.state}
      className={`mb-3 rounded-xl px-3 py-2 text-xs ${danger ? "bg-up/15 text-up" : "bg-gold/10 text-gold"}`}
    >
      {text[status.state]}
    </p>
  );
}
