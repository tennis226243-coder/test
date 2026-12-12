"use client";
import { StateChip } from "@/components/DataStatusBadge";
import { Card, Section, Stat } from "@/components/ui";
import { changeColor, compact, dateTime, num, pct } from "@/lib/format";
import type { DailySummary, StockLink, StockQuality } from "@/lib/types";
import { useApi } from "@/lib/useApi";

/** 銘柄ごとのデータ品質（提供元・取得時刻・検査結果） */
export function StockQualityCard({ q }: { q: StockQuality }) {
  return (
    <Card testId="stock-quality" className="text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <StateChip state={q.state} testId="stock-state" />
        <span className="text-ink-muted">{q.message}</span>
      </div>
      <div className="mt-2 space-y-0.5 text-ink-muted">
        {q.kind_label && <p data-testid="data-kind-label">データ種別：{q.kind_label}</p>}
        <p>提供元：{q.source_label || "—"}</p>
        {targetDate(q) && <p data-testid="target-date">対象日：{targetDate(q)}</p>}
        <p>最終取得：{q.fetched_at ? dateTime(q.fetched_at) : "—"}</p>
        <p>データ時刻：{q.as_of ? dateTime(q.as_of) : "—"}</p>
        {q.usage && <p data-testid="data-usage">用途：{q.usage}</p>}
        {q.realtime_judgement !== undefined && (
          <p data-testid="realtime-judgement" className={q.realtime_judgement ? "" : "text-warn"}>
            取引中のリアルタイム判定：{q.realtime_judgement ? "可" : "不可"}
          </p>
        )}
        {q.from_previous && <p className="text-up">今回の取得に失敗（前回のデータは現在値として使いません）</p>}
      </div>
      {q.issues.length > 0 && (
        <ul className="mt-2 space-y-0.5" data-testid="quality-issues">
          {q.issues.map((i, k) => (
            <li key={k} className={i.level === "invalid" ? "text-up" : i.level === "warning" ? "text-warn" : "text-ink-muted"}>
              ・{i.message}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/** 対象日（分足があれば分足の対象日、なければ日足の対象日）。取得日時とは別のもの */
function targetDate(q: StockQuality): string | null {
  const d = q.kind === "daily" ? q.daily_target_date : q.minute_target_date ?? q.daily_target_date;
  if (!d) return null;
  const [y, m, day] = d.split("-");
  return `${y}/${m}/${day}${q.kind === "daily" ? "（日足）" : ""}`;
}

/** 日足だけの分析（日足しか取得できない提供元のとき） */
export function DailySummaryCard({ d }: { d: DailySummary }) {
  return (
    <Section title={`日足分析（${d.date}）`} testId="daily-summary">
      <Card>
        <div className="flex items-baseline gap-2">
          <span className="text-2xl font-bold tabular-nums">{num(d.close)}円</span>
          <span className={`text-sm tabular-nums ${changeColor(d.change)}`}>
            {d.change > 0 ? "+" : ""}
            {num(d.change)}（{pct(d.change_pct)}）
          </span>
        </div>
        <p className="text-[11px] text-ink-faint">{d.date} の終値（現在値ではありません）</p>
        <div className="mt-3 grid grid-cols-3 gap-3">
          <Stat label="トレンド" value={d.trend} />
          <Stat label="RSI(14)" value={num(d.rsi14, 1)} />
          <Stat label="ATR(14)" value={num(d.atr14, 1)} />
          <Stat label="SMA5" value={num(d.sma5)} />
          <Stat label="SMA25" value={num(d.sma25)} />
          <Stat label="SMA75" value={num(d.sma75)} />
          <Stat label="20日高値" value={num(d.high_20d)} />
          <Stat label="20日安値" value={num(d.low_20d)} />
          <Stat label="平均売買代金" value={d.avg_turnover_20d ? `${compact(d.avg_turnover_20d)}円` : "—"} />
        </div>
        <p className="mt-3 text-[11px] text-warn">日足のみのため、当日のエントリー・利確・損切の提示は行いません。</p>
      </Card>
    </Section>
  );
}

/** 外部サイトへのリンク（自動取得はしない） */
export function StockLinks({ code }: { code: string }) {
  const { data } = useApi<{ links: StockLink[]; note: string }>(`/stocks/${code}/links`);
  if (!data || data.links.length === 0) return null;
  return (
    <Section title="外部サイトで確認" testId="stock-links">
      <Card className="text-xs">
        <div className="flex flex-wrap gap-2">
          {data.links.map((l) => (
            <a
              key={l.name}
              href={l.url}
              target="_blank"
              rel="noopener noreferrer"
              className="min-h-[40px] rounded-lg border border-navy-500 px-3 py-2 text-ink"
            >
              {l.label}
            </a>
          ))}
        </div>
        <p className="mt-2 text-ink-faint">{data.note}</p>
      </Card>
    </Section>
  );
}
