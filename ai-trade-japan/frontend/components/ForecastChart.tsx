"use client";
import { useState } from "react";
import { Card, ErrorBox, Loading } from "@/components/ui";
import { num, time } from "@/lib/format";
import type { ForecastResponse } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const HORIZONS = [
  { steps: 3, label: "15分先" },
  { steps: 6, label: "30分先" },
  { steps: 12, label: "60分先" },
] as const;

const W = 340;
const H = 200;
const PAD = { l: 8, r: 56, t: 12, b: 24 };

/**
 * 株価の予想レンジ（統計的な目安）。
 * 実線＝これまでの5分足の終値、点線＝予想の中心、濃い帯＝68%の範囲、薄い帯＝95%の範囲。
 */
export function ForecastChart({ code }: { code: string }) {
  const [steps, setSteps] = useState<number>(6);
  const { data, error, reload } = useApi<ForecastResponse>(`/stocks/${code}/forecast?steps=${steps}`, 60000);

  return (
    <Card testId="forecast" className="text-sm">
      <div role="radiogroup" aria-label="予想する時間" className="mb-3 grid grid-cols-3 gap-1 rounded-2xl bg-black/25 p-1">
        {HORIZONS.map((h) => (
          <button
            key={h.steps}
            type="button"
            role="radio"
            aria-checked={steps === h.steps}
            data-testid={`forecast-h-${h.steps}`}
            onClick={() => setSteps(h.steps)}
            className={`min-h-[40px] rounded-xl text-sm font-bold transition ${steps === h.steps ? "btn-gold" : "text-ink-muted"}`}
          >
            {h.label}
          </button>
        ))}
      </div>

      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && !data.available && (
        <p data-testid="forecast-unavailable" className="rounded-2xl bg-warn/10 px-3 py-3 text-warn">
          {data.reason}
        </p>
      )}
      {data && data.available && <ForecastBody f={data} />}
      {data && <p className="mt-3 text-xs leading-relaxed text-ink-faint">{data.disclaimer}</p>}
    </Card>
  );
}

function ForecastBody({ f }: { f: ForecastResponse }) {
  const hist = f.history ?? [];
  const pts = f.points ?? [];
  const last = pts[pts.length - 1];
  const n = hist.length + pts.length; // 横軸は足の本数（昼休みは詰める）
  const values = [...hist.flatMap((h) => [h.high, h.low]), ...pts.flatMap((p) => [p.lo95, p.hi95])];
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  const pad = (hi - lo) * 0.08 || hi * 0.002;
  lo -= pad;
  hi += pad;
  const x = (i: number) => PAD.l + (i / Math.max(1, n - 1)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo)) * (H - PAD.t - PAD.b);
  const bi = hist.length - 1; // 起点（最後の確定足）
  const base = f.base_price ?? hist[bi]?.close ?? 0;

  const band = (loKey: "lo68" | "lo95", hiKey: "hi68" | "hi95") => {
    const top = [`${x(bi)},${y(base)}`, ...pts.map((p, k) => `${x(bi + 1 + k)},${y(p[hiKey])}`)];
    const bottom = pts.map((p, k) => `${x(bi + 1 + k)},${y(p[loKey])}`).reverse();
    return [...top, ...bottom].join(" ");
  };
  const histLine = hist.map((h, i) => `${x(i)},${y(h.close)}`).join(" ");
  const centerLine = [`${x(bi)},${y(base)}`, ...pts.map((p, k) => `${x(bi + 1 + k)},${y(p.center)}`)].join(" ");
  const ticks = [0, 1, 2, 3].map((k) => lo + ((hi - lo) * (k + 0.5)) / 4);
  const up = last ? last.center >= base : true;
  const cal = f.calibration;

  return (
    <>
      <div className="flex items-baseline justify-between gap-2">
        <div>
          <p className="text-xs text-ink-muted">{time(f.base_time)} 時点の株価</p>
          <p className="text-2xl font-bold tracking-tight tabular-nums">{num(base)}<span className="ml-0.5 text-base">円</span></p>
        </div>
        {last && (
          <div className="text-right" data-testid="forecast-summary">
            <p className="text-xs text-ink-muted">{time(last.time)} の足の予想（中心）</p>
            <p className={`text-lg font-bold tabular-nums ${up ? "text-up" : "text-down"}`}>
              {num(last.center)}円
            </p>
            <p className="text-xs tabular-nums text-ink-muted">
              68%：{num(last.lo68)}〜{num(last.hi68)}
            </p>
          </div>
        )}
      </div>

      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="mt-3 w-full"
        role="img"
        aria-label={`予想レンジのチャート。${last ? `${time(last.time)} の足は68%の確率で ${num(last.lo68)}円から${num(last.hi68)}円` : ""}`}
        data-testid="forecast-chart"
      >
        <defs>
          <linearGradient id="fc-band" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#d9b45f" stopOpacity="0.35" />
            <stop offset="100%" stopColor="#d9b45f" stopOpacity="0.12" />
          </linearGradient>
        </defs>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} stroke="rgba(255,255,255,0.06)" />
            <text x={W - PAD.r + 6} y={y(v) + 4} fontSize="10" fill="#8d9ab3" className="tabular-nums">
              {num(v)}
            </text>
          </g>
        ))}
        <line x1={x(bi)} x2={x(bi)} y1={PAD.t} y2={H - PAD.b} stroke="rgba(217,180,95,0.45)" strokeDasharray="2 3" />
        <polygon points={band("lo95", "hi95")} fill="url(#fc-band)" opacity="0.55" />
        <polygon points={band("lo68", "hi68")} fill="url(#fc-band)" />
        <polyline points={histLine} fill="none" stroke="#eef2f9" strokeWidth="1.6" strokeLinejoin="round" />
        <polyline points={centerLine} fill="none" stroke="#f6e3a8" strokeWidth="1.6" strokeDasharray="4 3" />
        <circle cx={x(bi)} cy={y(base)} r="3.5" fill="#f6e3a8" stroke="#04060c" strokeWidth="1.5" />
        <text x={PAD.l} y={H - 6} fontSize="10" fill="#8d9ab3">{time(hist[0]?.time)}</text>
        <text x={x(bi)} y={H - 6} fontSize="10" fill="#d9b45f" textAnchor="middle">現在</text>
        {last && (
          <text x={W - PAD.r} y={H - 6} fontSize="10" fill="#8d9ab3" textAnchor="end">{time(last.time)}</text>
        )}
      </svg>

      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted">
        <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-4 bg-ink" />実際の株価</span>
        <span className="flex items-center gap-1.5"><span className="inline-block w-4 border-t-2 border-dashed border-[#f6e3a8]" />予想の中心</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-2.5 w-4 rounded-sm bg-gold/40" />68%の範囲</span>
        <span className="flex items-center gap-1.5"><span className="inline-block h-2.5 w-4 rounded-sm bg-gold/15" />95%の範囲</span>
      </div>

      <table className="mt-3 w-full text-xs tabular-nums" data-testid="forecast-table">
        <thead className="text-ink-muted">
          <tr>
            <th className="py-1 text-left font-normal">足（開始）</th>
            <th className="py-1 text-right font-normal">中心</th>
            <th className="py-1 text-right font-normal">68%の範囲</th>
            <th className="py-1 text-right font-normal">95%の範囲</th>
          </tr>
        </thead>
        <tbody>
          {pts
            .filter((_, k) => k === 0 || k === pts.length - 1 || (k + 1) % 3 === 0)
            .map((p) => (
              <tr key={p.time} className="border-t border-white/[0.06]">
                <td className="py-1.5">{time(p.time)}</td>
                <td className="py-1.5 text-right">{num(p.center)}</td>
                <td className="py-1.5 text-right">{num(p.lo68)}〜{num(p.hi68)}</td>
                <td className="py-1.5 text-right text-ink-muted">{num(p.lo95)}〜{num(p.hi95)}</td>
              </tr>
            ))}
        </tbody>
      </table>

      {cal && cal.samples > 0 && (
        <div className="mt-3 rounded-2xl border border-white/[0.06] bg-black/20 px-3 py-2.5" data-testid="forecast-calibration">
          <p className="font-semibold">
            過去の検証（同じ方法で{cal.samples}回）
            {f.sample && <span className="ml-1 text-xs font-normal text-warn">※サンプルデータでの結果。実データの成績ではありません</span>}
          </p>
          <dl className="mt-1 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 text-sm">
            <dt className="text-ink-muted">68%の範囲に入った割合</dt>
            <dd className="text-right tabular-nums">{cal.within68_pct ?? "—"}%</dd>
            <dt className="text-ink-muted">95%の範囲に入った割合</dt>
            <dd className="text-right tabular-nums">{cal.within95_pct ?? "—"}%</dd>
            <dt className="text-ink-muted">上げ下げの向きが当たった割合</dt>
            <dd className="text-right tabular-nums">{cal.direction_hit_pct ?? "—"}%</dd>
          </dl>
          <p className="mt-1 text-xs text-ink-faint">
            各時点でそれまでのデータだけを使って予想し、実際の株価と比べた結果です。向きの的中率が50%前後なら、向きの予想には意味がありません。
          </p>
        </div>
      )}
      {f.reference_only && <p className="mt-2 text-xs text-warn">遅延データからの予想です。現在の価格とは異なります（参考）。</p>}
      {(f.notes ?? []).map((n) => (
        <p key={n} className="mt-2 text-xs text-warn">{n}</p>
      ))}
      <p className="mt-2 text-xs text-ink-faint">{f.method}（1本あたりの値動き {f.sigma_pct}%）</p>
    </>
  );
}
