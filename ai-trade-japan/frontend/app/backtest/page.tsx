"use client";
import { useEffect, useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, Empty, ErrorBox, Section, Stat } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { EXIT_TEXT, changeColor, dateTime, dirColor, dirLabel, modeLabel, signedYen } from "@/lib/format";
import type { BacktestRun, Mode } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function BacktestPage() {
  const { toast } = useApp();
  const list = useApi<BacktestRun[]>("/backtest");
  const reloadList = list.reload;
  const [mode, setMode] = useState<Mode>("cautious");
  const [days, setDays] = useState(5);
  const [current, setCurrent] = useState<BacktestRun | null>(null);
  const [error, setError] = useState<string | null>(null);

  // 実行中は2秒ごとに結果を確認する
  useEffect(() => {
    if (!current || current.status !== "running") return;
    const id = setInterval(async () => {
      try {
        const r = await api<BacktestRun>(`/backtest/${current.id}`);
        if (r.status !== "running") {
          setCurrent(r);
          void reloadList();
        }
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "結果を取得できません");
      }
    }, 2000);
    return () => clearInterval(id);
  }, [current, reloadList]);

  async function run() {
    setError(null);
    try {
      setCurrent(await post<BacktestRun>("/backtest", { mode, days }));
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "開始できませんでした", "error");
    }
  }

  async function open(id: number) {
    try {
      setCurrent(await api<BacktestRun>(`/backtest/${id}`));
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "開けませんでした", "error");
    }
  }

  const m = current?.metrics;
  const res = current?.result;
  return (
    <div data-testid="page-backtest">
      <h1 className="text-lg font-extrabold">バックテスト</h1>
      <p className="mt-1 text-xs text-ink-muted">
        過去の各5分足の時点までのデータだけで判定し（先読みなし）、次の足で約定、手数料・スリッページ・資金管理の条件を適用して検証します。
      </p>
      <Card className="mt-3">
        <div className="grid grid-cols-2 gap-2">
          {(["cautious", "aggressive"] as const).map((x) => (
            <button
              key={x}
              type="button"
              onClick={() => setMode(x)}
              data-testid={`bt-mode-${x}`}
              className={`min-h-[44px] rounded-xl text-sm font-bold ${mode === x ? "bg-gold text-abyss" : "bg-navy-700 text-ink-muted"}`}
            >
              {modeLabel(x)}モード
            </button>
          ))}
        </div>
        <label className="mt-3 block text-xs text-ink-muted">
          期間（営業日）
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            data-testid="bt-days"
            className="mt-1 min-h-[48px] w-full rounded-xl border border-navy-500 bg-navy-900 px-3 text-ink"
          >
            {[1, 3, 5, 10, 20].map((d) => (
              <option key={d} value={d}>
                {d}日
              </option>
            ))}
          </select>
        </label>
        <Button onClick={run} disabled={current?.status === "running"} className="mt-3 w-full" testId="bt-run">
          {current?.status === "running" ? "実行中…（1日あたり数秒）" : "実行する"}
        </Button>
      </Card>
      {error && <ErrorBox message={error} />}
      {current?.status === "error" && <ErrorBox message={current.error ?? "失敗しました"} />}
      {current?.params.provider === "sample" && current.status === "done" && (
        <p className="mt-3 rounded-xl bg-gold/10 px-3 py-2 text-xs text-gold">
          サンプルデータでの結果です。実際の相場での成績を表すものではありません。
        </p>
      )}
      {m && current?.status === "done" && (
        <Section title={`結果（${modeLabel(current.params.mode)}モード・${current.params.days}日）`} testId="bt-result">
          <Card>
            <div className="grid grid-cols-3 gap-3">
              <Stat label="取引回数" value={m.trades} testId="bt-trades" />
              <Stat label="勝率" value={`${m.win_rate}%`} testId="bt-winrate" />
              <Stat label="総損益" value={signedYen(m.total_pnl)} className={changeColor(m.total_pnl)} />
              <Stat label="平均利益" value={signedYen(m.avg_win)} />
              <Stat label="平均損失" value={signedYen(m.avg_loss)} />
              <Stat label="PF" value={m.profit_factor ?? "—"} />
              <Stat label="最大DD" value={signedYen(-m.max_drawdown)} />
              <Stat label="期待値/回" value={signedYen(m.expectancy)} />
              <Stat label="連勝/連敗" value={`${m.max_win_streak}/${m.max_loss_streak}`} />
            </div>
          </Card>
          {res && res.trades.length > 0 ? (
            <ul className="mt-3 space-y-2 text-xs">
              {res.trades.map((t, i) => (
                <li key={i} className="flex justify-between gap-2 rounded-xl bg-navy-800 p-2">
                  <span className="min-w-0 truncate">
                    {t.day.slice(5)} {t.entry_time}→{t.exit_time} <span className={dirColor(t.direction)}>{dirLabel(t.direction)}</span> {t.name}（{EXIT_TEXT[t.reason]}）
                  </span>
                  <span className={`shrink-0 tabular-nums ${changeColor(t.pnl)}`}>{signedYen(t.pnl)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <Empty>この期間・条件では取引が発生しませんでした</Empty>
          )}
        </Section>
      )}
      <Section title="過去の実行">
        {list.data && list.data.length === 0 && <Empty>まだ実行していません</Empty>}
        <ul className="space-y-2">
          {list.data?.map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => open(r.id)} className="flex min-h-[48px] w-full items-center justify-between rounded-xl bg-navy-800 px-3 text-left text-xs">
                <span>
                  {dateTime(r.created_at)}・{modeLabel(r.params.mode)}・{r.params.days}日
                </span>
                <span className="tabular-nums">
                  {r.status === "done" && r.metrics ? `${r.metrics.trades}回 勝率${r.metrics.win_rate}% ${signedYen(r.metrics.total_pnl)}` : r.status === "running" ? "実行中" : "失敗"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Section>
      <p className="mt-4 text-[11px] text-ink-faint">過去の結果は将来の成績を保証しません。</p>
    </div>
  );
}
