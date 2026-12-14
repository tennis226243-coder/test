"use client";
import { useEffect, useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, Empty, ErrorBox, Section, Stat } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { EXIT_TEXT, changeColor, dateTime, dirColor, dirLabel, modeLabel, signedYen } from "@/lib/format";
import type { BacktestRun, BtMetrics, Mode } from "@/lib/types";
import { useApi } from "@/lib/useApi";

type RunMode = Mode | "compare";
type Kind = "sample" | "real";

function Metrics({ m, testPrefix = "bt" }: { m: BtMetrics; testPrefix?: string }) {
  return (
    <div className="grid grid-cols-3 gap-3">
      <Stat label="取引回数" value={m.trades} testId={`${testPrefix}-trades`} />
      <Stat label="勝率" value={`${m.win_rate}%`} testId={`${testPrefix}-winrate`} />
      <Stat label="総損益" value={signedYen(m.total_pnl)} className={changeColor(m.total_pnl)} />
      <Stat label="総利益" value={signedYen(m.gross_profit ?? null)} className="text-up" testId={`${testPrefix}-gross-profit`} />
      <Stat label="総損失" value={signedYen(m.gross_loss ?? null)} className="text-down" />
      <Stat label="PF" value={m.profit_factor ?? "—"} />
      <Stat label="平均利益" value={signedYen(m.avg_win)} />
      <Stat label="平均損失" value={signedYen(m.avg_loss)} />
      <Stat label="期待値/回" value={signedYen(m.expectancy)} />
      <Stat label="最大DD" value={signedYen(-m.max_drawdown)} />
      <Stat label="連勝/連敗" value={`${m.max_win_streak}/${m.max_loss_streak}`} />
    </div>
  );
}

function KindNotice({ run }: { run: BacktestRun }) {
  const sample = (run.params.data_kind ?? (run.params.provider === "sample" ? "sample" : "real")) === "sample";
  return sample ? (
    <p data-testid="bt-sample-notice" className="mt-3 rounded-xl bg-gold/10 px-3 py-2 text-xs text-gold">
      サンプル（合成）データでの結果です。実際の相場での成績を表すものではありません。
    </p>
  ) : (
    <p className="mt-3 rounded-xl bg-white/[0.04] px-3 py-2 text-xs text-ink-muted">
      実データ（{run.params.provider_label ?? run.params.provider}）での結果です。
    </p>
  );
}

export default function BacktestPage() {
  const { toast } = useApp();
  const [kind, setKind] = useState<Kind>("sample");
  const list = useApi<BacktestRun[]>(`/backtest?kind=${kind}`);
  const reloadList = list.reload;
  const [mode, setMode] = useState<RunMode>("cautious");
  const [days, setDays] = useState(5);
  const [runs, setRuns] = useState<BacktestRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const running = runs.some((r) => r.status === "running");

  // 実行中は2秒ごとに結果を確認する
  useEffect(() => {
    if (!running) return;
    const id = setInterval(async () => {
      try {
        const next = await Promise.all(runs.map((r) => (r.status === "running" ? api<BacktestRun>(`/backtest/${r.id}`) : r)));
        setRuns(next);
        if (next.every((r) => r.status !== "running")) void reloadList();
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "結果を取得できません");
      }
    }, 2000);
    return () => clearInterval(id);
  }, [runs, running, reloadList]);

  async function run() {
    setError(null);
    try {
      const r = await post<BacktestRun & { group_ids: number[] }>("/backtest", { mode, days });
      const ids = r.group_ids ?? [r.id];
      setRuns(await Promise.all(ids.map((id) => api<BacktestRun>(`/backtest/${id}`))));
      if (r.params.data_kind) setKind(r.params.data_kind);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "開始できませんでした", "error");
    }
  }

  async function open(id: number) {
    try {
      setRuns([await api<BacktestRun>(`/backtest/${id}`)]);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "開けませんでした", "error");
    }
  }

  const done = runs.filter((r) => r.status === "done" && r.metrics);
  const first = done[0] ?? null;
  const compare = done.length === 2;
  const single = done.length === 1 ? first : null;
  const res = single?.result;
  return (
    <div data-testid="page-backtest">
      <h1 className="text-lg font-extrabold">バックテスト</h1>
      <p className="mt-1 text-xs text-ink-muted">
        過去の各5分足の時点までのデータだけで判定し（先読みなし）、直後の1分足の始値で約定、手数料・スリッページ・資金管理の条件を適用して検証します。
        約定のない分・ストップ高安・データ不整合の日は見送ります。
      </p>
      <Card className="mt-3">
        <div className="grid grid-cols-3 gap-2">
          {(["cautious", "aggressive", "compare"] as const).map((x) => (
            <button
              key={x}
              type="button"
              onClick={() => setMode(x)}
              data-testid={`bt-mode-${x}`}
              className={`min-h-[44px] rounded-xl text-sm font-bold ${mode === x ? "bg-gold text-abyss" : "bg-white/[0.06] text-ink-muted"}`}
            >
              {x === "compare" ? "両方を比較" : `${modeLabel(x)}モード`}
            </button>
          ))}
        </div>
        <label className="mt-3 block text-xs text-ink-muted">
          期間（営業日）
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            data-testid="bt-days"
            className="mt-1 min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 text-ink"
          >
            {[1, 3, 5, 10, 20].map((d) => (
              <option key={d} value={d}>
                {d}日
              </option>
            ))}
          </select>
        </label>
        <Button onClick={run} disabled={running} className="mt-3 w-full" testId="bt-run">
          {running ? "実行中…（1日あたり数秒）" : "実行する"}
        </Button>
      </Card>
      {error && <ErrorBox message={error} />}
      {runs
        .filter((r) => r.status === "error")
        .map((r) => (
          <ErrorBox key={r.id} message={r.error ?? "失敗しました"} />
        ))}
      {first && <KindNotice run={first} />}

      {compare && first && (
        <Section title={`慎重と積極の比較（${first.params.days}日）`} testId="bt-compare">
          <div className="space-y-3">
            {done.map((r) => (
              <Card key={r.id}>
                <p className="mb-2 text-sm font-bold">{modeLabel(r.params.mode)}モード</p>
                <Metrics m={r.metrics as BtMetrics} testPrefix={`bt-${r.params.mode}`} />
              </Card>
            ))}
          </div>
        </Section>
      )}

      {single && single.metrics && (
        <Section title={`結果（${modeLabel(single.params.mode)}モード・${single.params.days}日）`} testId="bt-result">
          <Card>
            <Metrics m={single.metrics} />
          </Card>
          {res?.skipped && Object.keys(res.skipped).length > 0 && (
            <p className="mt-2 text-xs text-ink-muted" data-testid="bt-skipped">
              見送り：{Object.entries(res.skipped).map(([k, v]) => `${k} ${v}件`).join("・")}
            </p>
          )}
          {res?.notes && res.notes.length > 0 && (
            <ul className="mt-2 space-y-0.5 text-xs text-ink-faint">
              {res.notes.map((n) => (
                <li key={n}>※{n}</li>
              ))}
            </ul>
          )}
          {res && res.trades.length > 0 ? (
            <ul className="mt-3 space-y-2 text-xs">
              {res.trades.map((t, i) => (
                <li key={i} className="flex justify-between gap-2 rounded-xl bg-white/[0.04] p-2">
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
        <div className="mb-2 grid grid-cols-2 gap-2" role="tablist">
          {(["sample", "real"] as const).map((k) => (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={kind === k}
              onClick={() => setKind(k)}
              data-testid={`bt-kind-${k}`}
              className={`min-h-[40px] rounded-xl text-xs font-bold ${kind === k ? "bg-white/10 text-ink" : "bg-white/[0.04] text-ink-muted"}`}
            >
              {k === "sample" ? "サンプルデータ" : "実データ"}
            </button>
          ))}
        </div>
        {list.data && list.data.length === 0 && <Empty>{kind === "real" ? "実データでの実行はまだありません" : "まだ実行していません"}</Empty>}
        <ul className="space-y-2">
          {list.data?.map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => open(r.id)} className="flex min-h-[48px] w-full items-center justify-between rounded-xl bg-white/[0.04] px-3 text-left text-xs">
                <span>
                  {dateTime(r.created_at)}・{modeLabel(r.params.mode)}・{r.params.days}日{r.params.group ? "・比較" : ""}
                </span>
                <span className="tabular-nums">
                  {r.status === "done" && r.metrics ? `${r.metrics.trades}回 勝率${r.metrics.win_rate}% ${signedYen(r.metrics.total_pnl)}` : r.status === "running" ? "実行中" : "失敗"}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Section>
      <p className="mt-4 text-xs text-ink-faint">過去の結果は将来の成績を保証しません。</p>
    </div>
  );
}
