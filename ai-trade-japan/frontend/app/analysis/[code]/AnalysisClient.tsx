"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useApp } from "@/components/AppContext";
import { ScoreBadge } from "@/components/CandidateCard";
import { DataNotice } from "@/components/DataStatusBadge";
import { BackIcon } from "@/components/Icons";
import { AiForecastPanel } from "@/components/AiForecastPanel";
import { ForecastChart } from "@/components/ForecastChart";
import { PriceChart } from "@/components/PriceChart";
import { DailySummaryCard, StockLinks, StockQualityCard } from "@/components/StockDataInfo";
import { StockFetchButton } from "@/components/StockFetch";
import { TradeForm } from "@/components/TradeForm";
import { Button, Card, ErrorBox, Loading, Section, Stat } from "@/components/ui";
import { ApiError, post } from "@/lib/api";
import { changeColor, dirColor, dirLabel, labelClass, modeLabel, num, pct, signedYen, time, yen } from "@/lib/format";
import type { Analysis, Explanation, SideAnalysis } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { validExplanation } from "@/lib/validate";

function Components({ side }: { side: SideAnalysis }) {
  return (
    <div className="space-y-2" data-testid="score-components">
      {side.components.map((c) => (
        <div key={c.key}>
          <div className="flex justify-between text-xs">
            <span className="text-ink-muted">{c.name}</span>
            <span className="tabular-nums">
              {num(c.score, 1)} / {c.max}
            </span>
          </div>
          <div className="mt-1 h-2 rounded-full bg-black/40">
            <div className="h-2 rounded-full bg-gradient-to-r from-[#a7803a] via-[#d9b45f] to-[#f6e3a8]" style={{ width: `${(c.score / c.max) * 100}%` }} />
          </div>
        </div>
      ))}
    </div>
  );
}

export default function AnalysisDetailPage() {
  const { code } = useParams<{ code: string }>();
  const router = useRouter();
  const { version, toast } = useApp();
  const { data, error, reload } = useApi<Analysis>(`/analysis/${code}?v=${version}`, 60000);
  const [exp, setExp] = useState<Explanation | null>(null);
  const [expLoading, setExpLoading] = useState(false);
  const [showForm, setShowForm] = useState(false);

  async function explain() {
    setExpLoading(true);
    try {
      const r = await post<unknown>(`/analysis/${code}/explain`);
      if (!validExplanation(r)) {
        toast("AI の解説の形式が正しくないため表示しません", "error");
        return;
      }
      setExp(r);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "AI の解説を取得できませんでした", "error");
    } finally {
      setExpLoading(false);
    }
  }

  async function addWatch() {
    try {
      await post("/watchlist", { code });
      toast("ウォッチリストに追加しました");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "追加できませんでした", "error");
    }
  }

  return (
    <div data-testid="page-analysis-detail">
      <button type="button" onClick={() => router.back()} className="-ml-2 mb-1 flex min-h-[44px] items-center gap-1 px-2 text-sm text-ink-muted">
        <BackIcon className="h-5 w-5" />
        戻る
      </button>
      {error && <ErrorBox message={error} onRetry={reload} />}
      {error && (
        <div className="mt-3">
          <StockFetchButton code={code} />
        </div>
      )}
      {!data && !error && <Loading />}
      {data && (
        <>
          <DataNotice status={data.status} />
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h1 className="truncate text-xl font-extrabold" data-testid="stock-name">
                {data.name}
              </h1>
              <p className="text-xs text-ink-muted">
                {data.code}・{data.market}・{modeLabel(data.mode)}モードで判定
              </p>
            </div>
            {data.available && <ScoreBadge score={data.best.score} />}
          </div>

          {data.data && (
            <div className="mt-3">
              <StockQualityCard q={data.data} />
            </div>
          )}
          <div className="mt-3">
            <StockFetchButton code={data.code} />
          </div>

          {!data.available ? (
            <>
              <Card className="mt-3">
                <p data-testid="not-available" className="text-sm text-warn">{data.reason}</p>
              </Card>
              {data.daily_summary && <DailySummaryCard d={data.daily_summary} />}
              {data.data?.kind === "eod_minute" && (
                <Section title="チャート（日次更新の分足・過去分析用）">
                  <PriceChart code={data.code} plan={null} initialTf="5m" />
                </Section>
              )}
              {data.daily_summary && data.data?.kind !== "eod_minute" && (
                <Section title="チャート（日足）">
                  <PriceChart code={data.code} plan={null} initialTf="1d" />
                </Section>
              )}
              <StockLinks code={data.code} />
            </>
          ) : (
            <>
              <div className="mt-2 flex flex-wrap items-baseline gap-2">
                <span className="text-3xl font-bold tracking-tight tabular-nums">{num(data.features.price)}<span className="ml-0.5 text-lg">円</span></span>
                <span className={`text-sm tabular-nums ${changeColor(data.features.change)}`}>
                  {data.features.change > 0 ? "+" : ""}
                  {num(data.features.change)}（{pct(data.features.change_pct)}）
                </span>
                <span className="text-xs text-ink-faint">{time(data.features.as_of)} の足まで</span>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <span data-testid="label" className={`rounded-md border px-2 py-1 text-xs font-bold ${labelClass(data.label)}`}>
                  {data.label}
                </span>
                <span data-testid="direction" className={`text-base font-extrabold ${dirColor(data.best.direction)}`}>
                  {dirLabel(data.best.direction)}
                </span>
                {data.best.triggers.map((t) => (
                  <span key={t.key} className="rounded-full border border-white/15 px-2 py-0.5 text-xs text-ink-muted">
                    {t.name}
                  </span>
                ))}
              </div>
              {data.reference_only && (
                <p data-testid="reference-only" className="mt-2 rounded-lg bg-warn/15 px-3 py-2 text-xs text-warn">
                  遅延データでの判定です。エントリー価格・条件は参考値で、現在の価格で成立することは保証されません。
                </p>
              )}
              {(data.blocked_by_data?.length ?? 0) > 0 && (
                <p data-testid="blocked-by-data" className="mt-2 rounded-lg bg-up/15 px-3 py-2 text-xs text-up">
                  データ：{data.blocked_by_data?.join("／")}
                </p>
              )}
              {data.blocked_by_risk.length > 0 && (
                <p className="mt-2 rounded-lg bg-up/15 px-3 py-2 text-xs text-up">資金管理：{data.blocked_by_risk.join("／")}</p>
              )}

              <Section title="チャート">
                <PriceChart code={data.code} plan={data.label === "様子見" ? null : data.best.plan} />
              </Section>

              <Section title="株価の予想レンジ" testId="forecast-section">
                <ForecastChart code={data.code} />
              </Section>

              <Section title="AI総合予測（AITJ・研究段階）" testId="ai-forecast-section">
                <AiForecastPanel code={data.code} />
              </Section>

              <Section title="売買計画" testId="plan">
                <Card>
                  <div className="grid grid-cols-3 gap-3 text-center">
                    <Stat label="エントリー" value={`${num(data.best.plan.entry_low)}〜${num(data.best.plan.entry_high)}`} testId="plan-entry" />
                    <Stat label="利確" value={num(data.best.plan.take_profit)} className="text-buy" testId="plan-tp" />
                    <Stat label="損切" value={num(data.best.plan.stop_loss)} className="text-sell" testId="plan-sl" />
                  </div>
                  <div className="mt-3 grid grid-cols-2 gap-3 border-t border-white/[0.08] pt-3">
                    <Stat label="推奨株数" value={`${num(data.best.plan.shares, 0)}株`} testId="plan-shares" />
                    <Stat label="必要資金" value={yen(data.best.plan.capital_needed)} />
                    <Stat label="想定利益（コスト込み）" value={signedYen(data.best.plan.expected_profit)} className="text-up" />
                    <Stat label="想定損失（コスト込み）" value={signedYen(-data.best.plan.expected_loss)} className="text-down" />
                    <Stat label="リスクリワード" value={data.best.plan.rr_net !== null ? `1:${data.best.plan.rr_net}` : "—"} testId="plan-rr" />
                    <Stat label="手数料・スリッページ" value={yen(data.best.plan.costs)} />
                  </div>
                  <ul className="mt-3 space-y-1 text-xs text-ink-muted">
                    <li>利確の根拠：{data.best.plan.tp_basis}</li>
                    <li>損切の根拠：{data.best.plan.sl_basis}</li>
                    {data.best.plan.notes.map((n) => <li key={n} className="text-warn">注意：{n}</li>)}
                    {data.best.plan.problems.map((n) => <li key={n} className="text-up">問題：{n}</li>)}
                  </ul>
                  <p className="mt-2 text-xs text-ink-faint">
                    1回の最大損失は資金の {data.settings.max_loss_per_trade_pct}%（{yen((data.settings.capital * data.settings.max_loss_per_trade_pct) / 100)}）までで計算
                  </p>
                </Card>
              </Section>

              <Section title="判定の条件" testId="gates">
                <Card>
                  <ul className="space-y-1.5 text-sm">
                    {data.best.gates.map((g) => (
                      <li key={g.key} className="flex items-center gap-2">
                        <span className={g.passed ? "text-buy" : "text-up"}>{g.passed ? "✓" : "✕"}</span>
                        <span className={g.passed ? "" : "text-ink-muted"}>{g.label}</span>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-xs text-ink-faint">
                    {data.thresholds.strong}点以上で「強い候補」、{data.thresholds.candidate}点以上で「候補」。条件を1つでも満たさない場合は「様子見」。
                  </p>
                </Card>
              </Section>

              <Section title="AIスコアの内訳">
                <Card>
                  <Components side={data.best} />
                  <p className="mt-3 text-xs text-ink-muted">
                    反対方向（{dirLabel(data.other.direction)}）のスコアは {data.other.score} 点
                  </p>
                </Card>
              </Section>

              <Section title="根拠">
                <Card>
                  {data.best.reasons.length === 0 ? (
                    <p className="text-sm text-ink-muted">目立った根拠はありません</p>
                  ) : (
                    <ul className="space-y-1 text-sm" data-testid="reasons">
                      {data.best.reasons.map((r) => <li key={r}>・{r}</li>)}
                    </ul>
                  )}
                </Card>
              </Section>

              <Section title="AIの解説">
                <Card testId="explanation">
                  {!exp ? (
                    <Button variant="ghost" onClick={explain} disabled={expLoading} testId="explain" className="w-full">
                      {expLoading ? "作成中…" : "AIの解説を表示"}
                    </Button>
                  ) : (
                    <div className="text-sm">
                      <p className="mb-2 text-xs text-ink-faint">
                        {exp.source === "llm" ? "AI（LLM）が計算結果をもとに作成" : "定型文"}・{time(exp.as_of)} の判定
                        {exp.note && <span className="block text-warn">{exp.note}</span>}
                      </p>
                      <p data-testid="explanation-summary">{exp.summary}</p>
                      <ul className="mt-2 space-y-1 text-ink-muted">{exp.points.map((p) => <li key={p}>・{p}</li>)}</ul>
                      {exp.risks.length > 0 && (
                        <ul className="mt-2 space-y-1 text-warn">{exp.risks.map((p) => <li key={p}>注意：{p}</li>)}</ul>
                      )}
                    </div>
                  )}
                </Card>
              </Section>

              <div className="mt-5 grid grid-cols-2 gap-3">
                <Button variant="ghost" onClick={addWatch} testId="add-watch">
                  ウォッチに追加
                </Button>
                <Button variant={data.best.direction === "buy" ? "buy" : "sell"} onClick={() => setShowForm((v) => !v)} testId="open-trade-form">
                  取引を記録
                </Button>
              </div>
              {showForm && (
                <div className="mt-3">
                  <TradeForm
                    code={data.code}
                    shortable={data.shortable}
                    defaults={{
                      direction: data.best.direction,
                      entry_price: data.best.plan.entry,
                      shares: data.best.plan.shares || 100,
                      planned_entry_low: data.best.plan.entry_low,
                      planned_entry_high: data.best.plan.entry_high,
                      planned_tp: data.best.plan.take_profit,
                      planned_sl: data.best.plan.stop_loss,
                      mode: data.mode,
                    }}
                    onDone={() => router.push("/portfolio")}
                  />
                </div>
              )}
              <StockLinks code={data.code} />
              <p className="mt-4 text-xs text-ink-faint">
                このアプリは発注しません。証券会社のアプリで発注した内容を記録してください。
                <Link href="/portfolio" className="ml-1 text-gold">取引履歴へ</Link>
              </p>
            </>
          )}
        </>
      )}
    </div>
  );
}
