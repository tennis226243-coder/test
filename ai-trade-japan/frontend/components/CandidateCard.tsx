"use client";
import Link from "next/link";
import { changeColor, compact, dirColor, dirLabel, labelClass, num, pct } from "@/lib/format";
import type { CandidateSummary } from "@/lib/types";

/** AIスコア（0〜100）をリングの長さで示す */
export function ScoreBadge({ score }: { score: number }) {
  const v = Math.max(0, Math.min(100, score));
  return (
    <div
      className="grid h-14 w-14 shrink-0 place-items-center rounded-full p-[3px]"
      style={{ background: `conic-gradient(#e9cc7f ${v * 3.6}deg, rgba(255,255,255,0.08) 0deg)` }}
      aria-label={`AIスコア ${score}`}
    >
      <div className="grid h-full w-full place-items-center rounded-full bg-[#0a1020]">
        <span className="text-lg font-extrabold tabular-nums text-gold-grad">{score}</span>
      </div>
    </div>
  );
}

export function CandidateCard({ c, showPlan = true }: { c: CandidateSummary; showPlan?: boolean }) {
  return (
    <Link
      href={`/analysis/${c.code}`}
      data-testid="candidate"
      data-code={c.code}
      className="glass block rounded-3xl p-4 transition active:scale-[0.99]"
    >
      <div className="flex items-start gap-3">
        {c.rank !== null && <span className="mt-1 w-5 text-center text-sm font-bold text-ink-faint">{c.rank}</span>}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-md border px-1.5 py-0.5 text-xs font-bold ${labelClass(c.label)}`}>{c.label}</span>
            <span className={`text-sm font-extrabold ${dirColor(c.direction)}`}>{dirLabel(c.direction)}</span>
            <span className="text-xs text-ink-faint">{c.market}</span>
            {c.reference_only && (
              <span data-testid="reference-only" className="rounded-md border border-warn/60 px-1.5 py-0.5 text-xs text-warn">
                遅延データ・参考
              </span>
            )}
          </div>
          <p className="mt-1 truncate text-lg font-bold leading-snug">
            {c.name} <span className="text-sm font-normal text-ink-muted">{c.code}</span>
          </p>
          <p className="text-base font-semibold tabular-nums">
            {num(c.price)}円{" "}
            <span className={changeColor(c.change)}>
              {c.change > 0 ? "+" : ""}
              {num(c.change)}（{pct(c.change_pct)}）
            </span>
          </p>
          <p className="text-xs text-ink-muted">
            出来高 {compact(c.volume)}株・売買代金 {compact(c.turnover)}円
          </p>
        </div>
        <ScoreBadge score={c.score} />
      </div>
      {showPlan && (
        <div className="mt-3 grid grid-cols-3 gap-2 rounded-2xl border border-white/5 bg-black/25 p-2.5 text-center text-sm tabular-nums">
          <div>
            <p className="text-ink-muted">エントリー{c.reference_only ? "（参考）" : ""}</p>
            <p className="font-semibold">
              {num(c.entry_low)}〜{num(c.entry_high)}
            </p>
          </div>
          <div>
            <p className="text-ink-muted">利確</p>
            <p className="font-semibold text-buy">{num(c.take_profit)}</p>
          </div>
          <div>
            <p className="text-ink-muted">損切</p>
            <p className="font-semibold text-sell">{num(c.stop_loss)}</p>
          </div>
        </div>
      )}
      {c.reasons.length > 0 && (
        <ul className="mt-2 space-y-1 text-sm text-ink-muted">
          {c.reasons.slice(0, 2).map((r) => (
            <li key={r}>・{r}</li>
          ))}
        </ul>
      )}
      {c.failed_gates.length > 0 && c.label === "様子見" && (
        <p className="mt-2 border-t border-white/[0.06] pt-2 text-sm text-warn">未達：{c.failed_gates.slice(0, 3).join("／")}</p>
      )}
    </Link>
  );
}
