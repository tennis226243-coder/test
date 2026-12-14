"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Card, ErrorBox, Loading } from "@/components/ui";
import { changeColor, dateTime, num, time } from "@/lib/format";
import type { AiForecastResponse, Aitj, DataDomain, HorizonPrediction, ReasonItem } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const HORIZONS: { key: string; short: string }[] = [
  { key: "5m", short: "5分" },
  { key: "15m", short: "15分" },
  { key: "30m", short: "30分" },
  { key: "close", short: "当日終値" },
  { key: "1d", short: "翌営業日" },
  { key: "5d", short: "5営業日" },
];

const DOMAIN_TEXT: Record<string, { text: string; cls: string }> = {
  sample: { text: "サンプル", cls: "border-warn/50 text-warn" },
  partial: { text: "一部のみ", cls: "border-warn/50 text-warn" },
  missing: { text: "未取得", cls: "border-white/20 text-ink-faint" },
  available: { text: "取得済み", cls: "border-buy/50 text-buy" },
};

const pctText = (p: number | null | undefined) => (p == null ? "—" : `${Math.round(p * 100)}%`);

/** −100〜+100 のスコアを中央から左右に伸びる棒で表示する。 */
function Diverging({ value }: { value: number | null }) {
  if (value == null) return <div className="h-2 rounded-full bg-black/30" />;
  const w = Math.min(50, (Math.abs(value) / 100) * 50);
  return (
    <div className="relative h-2 rounded-full bg-black/40">
      <span className="absolute left-1/2 top-[-2px] h-3 w-px bg-white/30" />
      <span
        className={`absolute top-0 h-2 rounded-full ${value >= 0 ? "bg-up/80" : "bg-down/80"}`}
        style={value >= 0 ? { left: "50%", width: `${w}%` } : { right: "50%", width: `${w}%` }}
      />
    </div>
  );
}

function AitjCard({ a }: { a: Aitj }) {
  const keys = ["M", "R", "I", "F", "S", "T", "N"];
  return (
    <div data-testid="aitj" className="rounded-2xl bg-black/20 p-3">
      <div className="flex items-baseline justify-between">
        <p className="text-xs text-ink-muted">AITJ 統合スコア（−100〜+100）</p>
        <p className="text-xs text-ink-faint">カバー率 {pctText(a.coverage)}</p>
      </div>
      <p data-testid="aitj-value" className={`text-2xl font-extrabold tabular-nums ${changeColor(a.value)}`}>
        {a.value == null ? "未取得" : `${a.value > 0 ? "+" : ""}${num(a.value, 1)}`}
      </p>
      <div className="mt-2 space-y-2">
        {keys.map((k) => {
          const c = a.components[k];
          if (!c) return null;
          return (
            <div key={k} data-testid={`aitj-${k}`}>
              <div className="flex justify-between text-xs">
                <span className="text-ink-muted">
                  {c.label}
                  <span className="ml-1 text-ink-faint">（重み {Math.round(c.weight * 100)}%）</span>
                </span>
                <span className={`tabular-nums ${c.score == null ? "text-ink-faint" : changeColor(c.score)}`}>
                  {c.score == null ? "未取得" : `${c.score > 0 ? "+" : ""}${num(c.score, 0)}`}
                </span>
              </div>
              <Diverging value={c.score} />
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-xs leading-relaxed text-ink-faint">
        未取得の要素は 0 とはみなさず、計算から外して残りの重みで按分しています（カバー率＝使えた重みの割合）。
        各要素は、その分野の指標だけで学習したモデルの見方を −100〜+100 で表したものです。
        上の上昇確率（全指標をまとめて学習したモデル）とは別の計算のため、向きが一致しないことがあります。
      </p>
    </div>
  );
}

function Reasons({ h }: { h: HorizonPrediction }) {
  const r = h.reasons;
  if (!r) return null;
  if (!r.available) return <p className="text-xs text-ink-faint">{r.note}</p>;
  const row = (x: ReasonItem, sign: "plus" | "minus") => (
    <li key={x.feature} className="flex justify-between gap-2">
      <span>{x.label}</span>
      <span className={`tabular-nums ${sign === "plus" ? "text-up" : "text-down"}`}>{num(x.value, 3)}</span>
    </li>
  );
  return (
    <div data-testid="ai-reasons" className="grid grid-cols-2 gap-3 text-xs">
      <div>
        <p className="mb-1 font-bold text-up">上昇の要因</p>
        <ul className="space-y-0.5">{(r.plus ?? []).length ? r.plus!.map((x) => row(x, "plus")) : <li className="text-ink-faint">なし</li>}</ul>
      </div>
      <div>
        <p className="mb-1 font-bold text-down">下落の要因</p>
        <ul className="space-y-0.5">{(r.minus ?? []).length ? r.minus!.map((x) => row(x, "minus")) : <li className="text-ink-faint">なし</li>}</ul>
      </div>
      <p className="col-span-2 text-ink-faint">
        {r.method}。{r.note}
      </p>
    </div>
  );
}

function HorizonDetail({ h }: { h: HorizonPrediction }) {
  if (!h.available) {
    return (
      <p data-testid="ai-h-unavailable" className="rounded-2xl bg-warn/10 px-3 py-3 text-sm text-warn">
        {h.reason}
      </p>
    );
  }
  const dir = h.direction === "up" ? "上昇寄り" : h.direction === "down" ? "下落寄り" : "方向感なし";
  const v = h.model!.validation;
  return (
    <div data-testid="ai-h-detail" className="space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-xs text-ink-muted">{dateTime(h.target_time)} の予想</span>
        <span data-testid="ai-pred-price" className="text-2xl font-extrabold tabular-nums">
          {num(h.pred_price)}
          <span className="ml-0.5 text-base">円</span>
        </span>
        <span className={`text-sm tabular-nums ${changeColor(h.pred_change_pct)}`}>
          {(h.pred_change_pct ?? 0) > 0 ? "+" : ""}
          {num(h.pred_change_pct, 2)}%
        </span>
      </div>
      <p className="text-xs text-ink-faint">
        基準：{time(h.base_time)} 時点 {num(h.base_price)}円{h.note ? `（${h.note}）` : ""}
      </p>
      <div className="grid grid-cols-3 gap-2 text-center">
        <div className="rounded-2xl bg-black/20 p-2">
          <p className="text-xs text-ink-muted">上昇確率</p>
          <p data-testid="ai-p-up" className="text-lg font-bold tabular-nums text-up">{pctText(h.p_up)}</p>
        </div>
        <div className="rounded-2xl bg-black/20 p-2">
          <p className="text-xs text-ink-muted">下落確率</p>
          <p className="text-lg font-bold tabular-nums text-down">{pctText(h.p_down)}</p>
        </div>
        <div className="rounded-2xl bg-black/20 p-2">
          <p className="text-xs text-ink-muted">見立て</p>
          <p className="text-base font-bold">{dir}</p>
        </div>
      </div>
      {h.range && (
        <div data-testid="ai-range" className="rounded-2xl bg-black/20 p-3 text-xs">
          <div className="flex justify-between">
            <span className="text-ink-muted">予想の範囲（68%）</span>
            <span className="tabular-nums">
              {num(h.range.lo68)} 〜 {num(h.range.hi68)} 円
            </span>
          </div>
          <div className="mt-1 flex justify-between">
            <span className="text-ink-muted">予想の範囲（95%）</span>
            <span className="tabular-nums">
              {num(h.range.lo95)} 〜 {num(h.range.hi95)} 円
            </span>
          </div>
          <div className="mt-1 flex justify-between">
            <span className="text-ink-muted">期間中の高値・安値の目安（中央値）</span>
            <span className="tabular-nums">
              {num(h.max_up_est)} ／ {num(h.max_down_est)} 円
            </span>
          </div>
        </div>
      )}
      <div className="grid grid-cols-2 gap-2 text-xs">
        <div className="rounded-2xl bg-black/20 p-2">
          <p className="text-ink-muted">予測の確信度（目安）</p>
          <p data-testid="ai-confidence" className="text-base font-bold tabular-nums">
            {h.confidence}（{h.confidence_label}）
          </p>
        </div>
        <div className="rounded-2xl bg-black/20 p-2">
          <p className="text-ink-muted">検証での成績（学習外）</p>
          <p className="text-base font-bold tabular-nums">
            AUC {num(v.auc, 2)}・的中 {pctText(v.hit)}
          </p>
          <p className="text-ink-faint">
            {v.period[0]}〜{v.period[1]}・{v.n}件
          </p>
        </div>
      </div>
      <p className="text-xs text-ink-faint">
        モデル：{h.model!.label}（{h.model!.candidate}）。AUC は 0.5 で偶然と同じ、1 に近いほど良い。
      </p>
      {h.aitj && <AitjCard a={h.aitj} />}
      <Reasons h={h} />
    </div>
  );
}

function Domains({ domains }: { domains: DataDomain[] }) {
  return (
    <details className="rounded-2xl bg-black/20 p-3 text-xs" data-testid="ai-domains">
      <summary className="cursor-pointer font-bold text-ink-muted">データの取得状況（8分野）</summary>
      <ul className="mt-2 space-y-2">
        {domains.map((d) => (
          <li key={d.key}>
            <div className="flex items-center justify-between gap-2">
              <span>{d.label}</span>
              <span data-testid={`domain-${d.key}`} className={`rounded-full border px-2 py-0.5 ${DOMAIN_TEXT[d.status]?.cls}`}>
                {DOMAIN_TEXT[d.status]?.text ?? d.status}
              </span>
            </div>
            <p className="text-ink-faint">{d.detail}</p>
            {d.status !== "available" && <p className="text-ink-faint">必要な対応：{d.needs}</p>}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** AI総合予測（AITJ・6つの予測期間）。既存の100点スコアとは別に表示する。 */
export function AiForecastPanel({ code }: { code: string }) {
  const { data, error, reload } = useApi<AiForecastResponse>(`/stocks/${code}/ai-forecast`, 60000);
  const [sel, setSel] = useState("close");

  // 学習中は 5 秒ごとに確認する
  useEffect(() => {
    if (data?.status !== "training") return;
    const id = setTimeout(() => void reload(), 5000);
    return () => clearTimeout(id);
  }, [data, reload]);

  // 選んだ期間が出せないときは、出せる最初の期間を選ぶ
  useEffect(() => {
    const hs = data?.horizons;
    if (hs && !hs[sel]?.available) {
      const first = HORIZONS.find((h) => hs[h.key]?.available);
      if (first) setSel(first.key);
    }
  }, [data, sel]);

  return (
    <Card testId="ai-forecast" className="text-sm">
      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2 text-xs">
            {data.model_status && (
              <span
                data-testid="ai-model-status"
                className={`rounded-full border px-2 py-0.5 ${data.model_status.approved ? "border-buy/50 text-buy" : "border-warn/50 text-warn"}`}
              >
                {data.model_status.label}
              </span>
            )}
            {data.sample && (
              <span data-testid="ai-sample" className="rounded-full border border-warn/50 px-2 py-0.5 text-warn">
                サンプルデータで学習（実際の成績ではありません）
              </span>
            )}
            <span className="rounded-full border border-white/15 px-2 py-0.5 text-ink-muted">業種：{data.sector ?? "未取得"}</span>
          </div>

          {data.status === "training" && <Loading text={data.reason} />}
          {data.status === "unavailable" && (
            <p data-testid="ai-unavailable" className="rounded-2xl bg-warn/10 px-3 py-3 text-warn">
              {data.reason}
            </p>
          )}

          {data.dfi && (
            <div data-testid="ai-dfi" className="rounded-2xl bg-black/20 p-3 text-xs">
              <div className="flex justify-between">
                <span className="text-ink-muted">データ信頼度（DFI）</span>
                <span className={`font-bold tabular-nums ${data.dfi.usable ? "text-ink" : "text-warn"}`}>
                  {num(data.dfi.value, 0)} / 100（{data.dfi.min} 未満は予測しない）
                </span>
              </div>
              {data.dfi.notes.length > 0 && <p className="mt-1 text-ink-faint">{data.dfi.notes.join("／")}</p>}
            </div>
          )}

          {data.horizons && (
            <>
              <div role="radiogroup" aria-label="予測期間" className="grid grid-cols-3 gap-1 rounded-2xl bg-black/25 p-1">
                {HORIZONS.map((h) => {
                  const p = data.horizons![h.key];
                  return (
                    <button
                      key={h.key}
                      type="button"
                      role="radio"
                      aria-checked={sel === h.key}
                      data-testid={`ai-h-${h.key}`}
                      onClick={() => setSel(h.key)}
                      className={`min-h-[44px] rounded-xl text-xs font-bold transition ${sel === h.key ? "btn-gold" : p?.available ? "text-ink" : "text-ink-faint"}`}
                    >
                      {h.short}
                      {p?.available && p.p_up != null && <span className="block font-normal tabular-nums opacity-80">上昇 {pctText(p.p_up)}</span>}
                    </button>
                  );
                })}
              </div>
              {data.horizons[sel] && <HorizonDetail h={data.horizons[sel]} />}
            </>
          )}

          <Domains domains={data.domains} />
          {data.model_status && (
            <p className="text-xs text-ink-faint">
              学習：{data.model_status.train_end} までのデータ（{dateTime(data.model_status.trained_at)} 学習）。
              <Link href="/research" className="ml-1 underline">
                研究・モデルの検証結果
              </Link>
            </p>
          )}
          {data.disclaimer && <p className="text-xs leading-relaxed text-ink-faint">{data.disclaimer}</p>}
        </div>
      )}
    </Card>
  );
}
