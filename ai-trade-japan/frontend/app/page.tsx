"use client";
import Link from "next/link";
import { useApp } from "@/components/AppContext";
import { CandidateCard } from "@/components/CandidateCard";
import { DataNotice } from "@/components/DataStatusBadge";
import { ModeSwitch } from "@/components/ModeSwitch";
import { RefreshPanel } from "@/components/RefreshPanel";
import { Sparkline } from "@/components/Sparkline";
import { Card, Empty, ErrorBox, Loading, Section, Stat } from "@/components/ui";
import { changeColor, num, pct, signedYen, time } from "@/lib/format";
import type { Overview, Portfolio } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function HomePage() {
  const { version } = useApp();
  const ov = useApi<Overview>(`/market/overview?v=${version}`, 30000);
  const pf = useApi<Portfolio>(`/portfolio/summary?v=${version}`, 30000);

  return (
    <div data-testid="page-home">
      <ModeSwitch />
      <div className="mt-3">
        <RefreshPanel />
      </div>
      <div className="mt-3">
        <DataNotice status={ov.data?.status ?? null} />
      </div>
      {ov.error && <ErrorBox message={ov.error} onRetry={ov.reload} />}
      {!ov.data && !ov.error && <Loading />}
      {ov.data && (
        <>
          <div className="grid grid-cols-2 gap-3" data-testid="indices">
            {ov.data.indices.map((i) => (
              <Card key={i.code} className="p-3">
                <p className="text-xs font-semibold tracking-wide text-ink-muted">{i.name}</p>
                {i.price === null ? (
                  <p className="mt-1 text-xs text-warn">{i.error}</p>
                ) : (
                  <>
                    <p className="mt-0.5 text-xl font-bold tracking-tight tabular-nums">{num(i.price, 2)}</p>
                    <p className={`text-xs tabular-nums ${changeColor(i.change)}`}>
                      {i.change !== null && i.change > 0 ? "+" : ""}
                      {num(i.change, 2)}（{pct(i.change_pct)}）
                    </p>
                    <Sparkline values={i.spark} up={(i.change ?? 0) >= 0} />
                    <p className="text-xs text-ink-faint">{time(i.as_of)} 時点</p>
                  </>
                )}
              </Card>
            ))}
          </div>

          <Section title="本日の損益">
            {pf.error && <ErrorBox message={pf.error} onRetry={pf.reload} />}
            {pf.data && (
              <Card testId="today-pnl">
                <div className="grid grid-cols-3 gap-3">
                  <Stat label="確定損益" value={signedYen(pf.data.today_realized)} className={changeColor(pf.data.today_realized)} testId="today-realized" />
                  <Stat label="含み損益" value={signedYen(pf.data.unrealized)} className={changeColor(pf.data.unrealized)} />
                  <Stat label="保有" value={`${pf.data.risk.open_positions}件`} />
                </div>
                {!pf.data.risk.allow_new && (
                  <p data-testid="risk-stop" className="mt-3 rounded-lg bg-up/15 px-3 py-2 text-xs text-up">
                    新規エントリー停止中：{pf.data.risk.reasons.join("／")}
                  </p>
                )}
                <p className="mt-2 text-xs text-ink-muted">
                  本日の損失上限 {signedYen(-pf.data.risk.daily_loss_limit)}・残り {num(pf.data.risk.remaining_loss_budget, 0)}円
                </p>
              </Card>
            )}
          </Section>

          <Section title="市場動向">
            <Card>
              <div className="grid grid-cols-3 gap-3 text-center">
                <Stat label="値上がり" value={ov.data.breadth.advancers} className="text-up" />
                <Stat label="値下がり" value={ov.data.breadth.decliners} className="text-down" />
                <Stat label="変わらず" value={ov.data.breadth.unchanged} />
              </div>
              <p className="mt-2 text-xs text-ink-faint">対象 {ov.data.breadth.universe} 銘柄で集計</p>
              <div className="mt-3 grid grid-cols-2 gap-3 text-xs">
                <div>
                  <p className="mb-1 text-ink-muted">値上がり率上位</p>
                  {ov.data.gainers.map((m) => (
                    <Link key={m.code} href={`/analysis/${m.code}`} className="flex justify-between py-1">
                      <span className="truncate">{m.name}</span>
                      <span className={changeColor(m.change_pct)}>{pct(m.change_pct)}</span>
                    </Link>
                  ))}
                </div>
                <div>
                  <p className="mb-1 text-ink-muted">値下がり率上位</p>
                  {ov.data.losers.map((m) => (
                    <Link key={m.code} href={`/analysis/${m.code}`} className="flex justify-between py-1">
                      <span className="truncate">{m.name}</span>
                      <span className={changeColor(m.change_pct)}>{pct(m.change_pct)}</span>
                    </Link>
                  ))}
                </div>
              </div>
            </Card>
          </Section>

          <Section
            title="本日のAIシグナル"
            testId="signals"
            action={
              <Link href="/screening" className="text-xs font-semibold text-gold">
                すべて見る
              </Link>
            }
          >
            {ov.data.signals.length === 0 ? (
              <Empty>現在、条件を満たす候補はありません（{ov.data.mode === "cautious" ? "慎重" : "積極"}モード）</Empty>
            ) : (
              <div className="space-y-3">
                {ov.data.signals.slice(0, 3).map((c) => (
                  <CandidateCard key={`${c.code}-${c.direction}`} c={c} />
                ))}
              </div>
            )}
          </Section>

          <Section title="注目銘柄（AIスコア上位）" testId="featured">
            <div className="space-y-3">
              {ov.data.featured.map((c) => (
                <CandidateCard key={`f-${c.code}`} c={c} showPlan={false} />
              ))}
            </div>
          </Section>
          <p className="mt-6 text-center text-xs text-ink-faint">
            投資助言ではありません。自動発注は行いません。売買はご自身の判断で行ってください。
          </p>
        </>
      )}
    </div>
  );
}
