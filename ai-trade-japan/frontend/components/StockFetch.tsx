"use client";
import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/components/AppContext";
import { StateChip } from "@/components/DataStatusBadge";
import { Button, Card } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { changeColor, dateTime, num, pct } from "@/lib/format";
import type { StockFetchResult } from "@/lib/types";

/** 1銘柄の株価を取得するボタン。結果（価格・データの種類・時刻）を onDone に渡す。 */
export function useStockFetch() {
  const { toast, bump } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<StockFetchResult | null>(null);

  async function run(code: string) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const r = await post<StockFetchResult>(`/stocks/${encodeURIComponent(code)}/fetch`);
      setResult(r);
      if (r.quote) toast(`${r.name} の株価を取得しました`);
      else toast(r.note ?? "株価を取得できませんでした", "error");
      bump(); // 分析・ウォッチなどを新しいデータで読み直す
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "株価を取得できませんでした");
    } finally {
      setBusy(false);
    }
  }
  return { run, busy, error, result };
}

export function StockFetchResultCard({ r, showLink = true }: { r: StockFetchResult; showLink?: boolean }) {
  return (
    <Card testId="fetch-result" className="text-sm">
      <div className="flex items-center justify-between gap-2">
        <p className="min-w-0 truncate font-bold">
          {r.name} <span className="text-xs font-normal text-ink-muted">{r.code}・{r.market}</span>
        </p>
        <StateChip state={r.data.state} testId="fetch-state" />
      </div>
      {r.quote ? (
        <>
          <p className="mt-1 flex flex-wrap items-baseline gap-2">
            <span className="text-2xl font-bold tabular-nums" data-testid="fetch-price">
              {num(r.quote.price)}円
            </span>
            <span className={`tabular-nums ${changeColor(r.quote.change)}`}>
              {r.quote.change > 0 ? "+" : ""}
              {num(r.quote.change)}（{pct(r.quote.change_pct)}）
            </span>
          </p>
          <p className="text-[11px] text-ink-muted" data-testid="fetch-as-of">
            {r.quote.basis}・{dateTime(r.quote.as_of)} 時点（前日終値 {num(r.quote.prev_close)}）
          </p>
          {r.data.state !== "realtime" && (
            <p className="mt-1 text-[11px] text-warn">
              {r.data.state === "sample"
                ? "サンプル（合成）データです。実際の株価ではありません。"
                : "リアルタイムの株価ではありません。現在の価格とは異なる可能性があります。"}
            </p>
          )}
        </>
      ) : (
        <p className="mt-2 text-up" data-testid="fetch-note">
          {r.note ?? "株価を取得できませんでした"}
        </p>
      )}
      <div className="mt-2 space-y-0.5 text-[11px] text-ink-muted">
        <p>
          取得時刻 {r.data.fetched_at ? dateTime(r.data.fetched_at) : "—"}・提供元 {r.data.source_label || "—"}
        </p>
        {r.sources_tried
          .filter((s) => s.error)
          .map((s) => (
            <p key={s.source} className="text-up">
              {s.label}：{s.error}
            </p>
          ))}
      </div>
      {showLink && (
        <Link href={`/analysis/${r.code}`} data-testid="fetch-open" className="mt-2 inline-block text-xs font-semibold text-gold">
          この銘柄の分析を見る →
        </Link>
      )}
    </Card>
  );
}

export function StockFetchButton({ code }: { code: string }) {
  const f = useStockFetch();
  return (
    <div>
      <Button variant="ghost" onClick={() => f.run(code)} disabled={f.busy} testId="fetch-this" className="w-full">
        {f.busy ? "取得中…" : "この銘柄の株価を取得"}
      </Button>
      {f.error && (
        <p role="alert" className="mt-2 text-xs text-up" data-testid="fetch-error">
          {f.error}
        </p>
      )}
    </div>
  );
}
