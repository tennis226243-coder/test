"use client";
import { useEffect, useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, Empty, ErrorBox, Loading, Section } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { dateTime, num } from "@/lib/format";
import type { GroupMetric, HorizonReport, ResearchRun } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const APPROVAL_TEXT: Record<ResearchRun["approval"], { text: string; cls: string }> = {
  pending: { text: "未判断", cls: "border-white/20 text-ink-muted" },
  approved: { text: "承認済み（使用中）", cls: "border-buy/50 text-buy" },
  rejected: { text: "却下", cls: "border-white/20 text-ink-faint" },
  replaced: { text: "過去に承認", cls: "border-white/20 text-ink-faint" },
};

const f2 = (x: number | null | undefined) => (x == null ? "—" : num(x, 3));
const pc = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 1000) / 10}%`);

function Groups({ title, rows }: { title: string; rows: GroupMetric[] | undefined }) {
  if (!rows?.length) return null;
  return (
    <div>
      <p className="mb-1 text-xs font-bold text-ink-muted">{title}</p>
      <table className="w-full text-xs tabular-nums">
        <tbody>
          {rows.map((g) => (
            <tr key={g.key} className="border-t border-white/[0.06]">
              <td className="py-1">{g.key}</td>
              <td className="text-right">{g.n}件</td>
              <td className="text-right">AUC {f2(g.auc)}</td>
              <td className="text-right">的中 {pc(g.hit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function HorizonBlock({ h }: { h: HorizonReport }) {
  if (h.error) {
    return (
      <Card className="text-sm">
        <p className="font-bold">{h.label}</p>
        <p className="text-warn">{h.error}</p>
      </Card>
    );
  }
  const sel = h.selection!;
  return (
    <Card testId={`rs-h-${h.horizon}`} className="space-y-3 text-sm">
      <div className="flex items-baseline justify-between">
        <p className="font-bold">
          {h.label}
          <span className="ml-2 text-xs text-ink-faint">{h.group}</span>
        </p>
        <p className="text-xs text-ink-faint">
          開発 {h.n?.dev}件・最終評価 {h.n?.holdout}件
        </p>
      </div>
      <p className="text-xs text-ink-faint">
        開発期間 {h.periods?.dev.join("〜")}／最終評価期間 {h.periods?.holdout.join("〜")}
      </p>
      <div className={`rounded-xl px-3 py-2 text-xs ${sel.proposed !== "lr_all" ? "bg-buy/10 text-buy" : "bg-white/[0.04] text-ink-muted"}`}>
        <p className="font-bold">提案：{sel.proposed}</p>
        <p>{sel.note}</p>
        <p className="text-ink-faint">{sel.reason}</p>
        {h.adoption_rule && <p className="text-ink-faint">採用の条件：{h.adoption_rule}</p>}
      </div>
      {h.existing_comparison && (
        <div className="rounded-xl bg-black/20 p-2 text-xs" data-testid={`rs-existing-${h.horizon}`}>
          <p className="font-bold text-ink-muted">既存の100点スコアとの比較（同じ{h.existing_comparison.n}時点）</p>
          <p className="tabular-nums">
            既存：AUC {f2(h.existing_comparison.existing.auc)}・的中 {pc(h.existing_comparison.existing.hit)}　／　新：AUC{" "}
            {f2(h.existing_comparison.new.auc)}・的中 {pc(h.existing_comparison.new.hit)}
          </p>
          <p className="text-ink-faint">{h.existing_comparison.note}</p>
        </div>
      )}
      <div className="grid grid-cols-2 gap-2 text-xs">
        {h.range && (
          <p className="rounded-xl bg-black/20 p-2">
            予想範囲の的中：68%帯 {pc(h.range.coverage68)}・95%帯 {pc(h.range.coverage95)}
          </p>
        )}
        {h.regression && (
          <p className="rounded-xl bg-black/20 p-2">
            収益率の誤差 RMSE {num((h.regression.rmse ?? 0) * 100, 3)}%（変化なし予測 {num((h.regression.rmse_zero ?? 0) * 100, 3)}%）
          </p>
        )}
      </div>
      <Groups title="相場の局面別（トレンド）" rows={h.by_regime?.trend} />
      <Groups title="相場の局面別（ボラティリティ）" rows={h.by_regime?.volatility} />
      <Groups title="業種別" rows={h.by_sector} />
      <details className="text-xs">
        <summary className="cursor-pointer text-ink-muted">特徴量（単独の順位相関 IC・重要度）</summary>
        <table className="mt-1 w-full tabular-nums">
          <tbody>
            {(h.univariate ?? []).slice(0, 12).map((u) => (
              <tr key={u.feature} className="border-t border-white/[0.06]">
                <td className="py-1">{u.feature}</td>
                <td className="text-right">{u.component}</td>
                <td className="text-right">IC {f2(u.ic)}</td>
                <td className="text-right">{u.stable ? "安定" : "不安定"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {h.importance && (
          <p className="mt-2 text-ink-faint">
            提案モデルの重要度上位：{h.importance.slice(0, 6).map((i) => `${i.feature} ${f2(i.value)}`).join("、")}
          </p>
        )}
        <p className="mt-1 text-ink-faint">重要度・相関は因果を示すものではありません。</p>
      </details>
    </Card>
  );
}

function RunDetail({ id, onChanged }: { id: number; onChanged: () => void }) {
  const { toast } = useApp();
  const { data, error, reload } = useApi<ResearchRun>(`/research/runs/${id}`);
  const [busy, setBusy] = useState(false);

  async function decide(kind: "approve" | "reject") {
    if (kind === "approve" && !window.confirm("この研究の提案を AI総合予測に使います。既存の売買ロジック（100点スコア）は変わりません。承認しますか？")) return;
    setBusy(true);
    try {
      await post(`/research/runs/${id}/${kind}`);
      toast(kind === "approve" ? "承認しました" : "却下しました");
      await reload();
      onChanged();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "操作に失敗しました", "error");
    } finally {
      setBusy(false);
    }
  }

  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return <Loading />;
  const rep = data.report;
  const summary = data.summary ?? [];
  const horizons = Array.from(new Set(summary.map((s) => s.horizon)));
  return (
    <div className="space-y-3" data-testid="research-detail">
      {rep?.disclaimers.map((d) => (
        <p key={d} className="rounded-xl bg-gold/10 px-3 py-2 text-xs text-gold">
          {d}
        </p>
      ))}
      {data.status === "done" && data.approval === "pending" && (
        <div className="grid grid-cols-2 gap-2">
          <Button onClick={() => decide("approve")} disabled={busy} testId="research-approve">
            承認して使う
          </Button>
          <Button variant="ghost" onClick={() => decide("reject")} disabled={busy} testId="research-reject">
            却下
          </Button>
        </div>
      )}
      {horizons.length > 0 && (
        <Card className="overflow-x-auto text-xs">
          <p className="mb-1 font-bold text-ink-muted">最終評価期間（学習に使っていない期間）の成績</p>
          <table className="w-full tabular-nums" data-testid="research-summary">
            <thead>
              <tr className="text-ink-faint">
                <th className="text-left">期間・候補</th>
                <th className="text-right">AUC</th>
                <th className="text-right">的中</th>
                <th className="text-right">期待値</th>
                <th className="text-right">PF</th>
              </tr>
            </thead>
            <tbody>
              {horizons.map((hz) =>
                summary
                  .filter((s) => s.horizon === hz)
                  .map((s, i) => (
                    <tr key={`${hz}-${s.candidate}`} className={`border-t border-white/[0.06] ${s.proposed ? "text-buy" : ""}`}>
                      <td className="py-1">
                        {i === 0 && <span className="mr-1 font-bold text-ink">{s.label}</span>}
                        {s.candidate}
                        {s.proposed && " ★"}
                      </td>
                      <td className="text-right">{f2(s.auc)}</td>
                      <td className="text-right">{pc(s.hit)}</td>
                      <td className="text-right">{s.expectancy == null ? "—" : `${num(s.expectancy * 100, 3)}%`}</td>
                      <td className="text-right">{s.pf == null ? "—" : num(s.pf, 2)}</td>
                    </tr>
                  )),
              )}
            </tbody>
          </table>
          <p className="mt-1 text-ink-faint">★＝提案。期待値はコスト（往復0.10%）控除後の1回あたりの対数収益率。上昇の割合が偏る期間は的中率だけで判断しないでください。</p>
        </Card>
      )}
      {rep && Object.values(rep.horizons).map((h) => <HorizonBlock key={h.horizon} h={h} />)}
      {rep && <p className="text-xs text-ink-faint">実行時間 {rep.elapsed_sec} 秒・提供元 {rep.provider_label}</p>}
    </div>
  );
}

export default function ResearchPage() {
  const { toast } = useApp();
  const list = useApi<ResearchRun[]>("/research/runs");
  const [sel, setSel] = useState<number | null>(null);
  const [starting, setStarting] = useState(false);
  const runs = list.data ?? [];
  const running = runs.some((r) => r.status === "running");
  const active = runs.find((r) => r.approval === "approved");
  const reloadList = list.reload;

  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => void reloadList(), 5000);
    return () => clearInterval(id);
  }, [running, reloadList]);

  async function start() {
    setStarting(true);
    try {
      const r = await post<ResearchRun>("/research/runs", { intraday_days: 60, daily_days: 250 });
      toast("研究を開始しました（数分かかります）");
      setSel(r.id);
      await reloadList();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "開始できませんでした", "error");
    } finally {
      setStarting(false);
    }
  }

  async function reset() {
    if (!window.confirm("承認を取り消して、基準モデル（ロジスティック回帰）に戻しますか？")) return;
    try {
      await api("/research/active/reset", { method: "POST" });
      toast("基準モデルに戻しました");
      await reloadList();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "操作に失敗しました", "error");
    }
  }

  return (
    <div data-testid="page-research">
      <h1 className="text-lg font-extrabold">研究（予測モデルの検証）</h1>
      <p className="mt-1 text-xs leading-relaxed text-ink-muted">
        テクニカル・需給・市場・業種の指標と、独自指標（SPDI・MAAI・AITJ）、機械学習（ロジスティック回帰・ランダムフォレスト・LightGBM）を、
        6つの予測期間ごとに時系列で検証します。結果は提案として保存し、あなたが承認したときだけ「AI総合予測」に使います。
        既存の売買ロジック（100点スコア・売買計画）は変わりません。自動発注はしません。
      </p>
      <Card className="mt-3 text-sm">
        <p className="text-xs text-ink-muted">AI総合予測で使用中のモデル</p>
        <p data-testid="research-active" className="font-bold">
          {active ? `研究 #${active.id} の提案（${dateTime(active.decided_at)} 承認）` : "基準モデル（ロジスティック回帰・未承認）"}
        </p>
        {active && (
          <button type="button" onClick={reset} className="mt-2 min-h-[44px] text-xs text-ink-muted underline">
            承認を取り消して基準モデルに戻す
          </button>
        )}
      </Card>
      <div className="mt-3">
        <Button onClick={start} disabled={starting || running} testId="research-start" className="w-full">
          {running ? "研究を実行中…" : "研究を実行する"}
        </Button>
      </div>

      <Section title="研究の結果">
        {list.error && <ErrorBox message={list.error} onRetry={list.reload} />}
        {!list.data && !list.error && <Loading />}
        {list.data && runs.length === 0 && <Empty>まだ研究を実行していません</Empty>}
        <div className="space-y-2">
          {runs.map((r) => (
            <button
              key={r.id}
              type="button"
              data-testid={`research-run-${r.id}`}
              onClick={() => setSel(sel === r.id ? null : r.id)}
              className={`glass w-full rounded-2xl p-3 text-left text-sm ${sel === r.id ? "ring-1 ring-gold/60" : ""}`}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold">#{r.id}</span>
                <span className="text-xs text-ink-faint">{dateTime(r.created_at)}</span>
                <span className="text-xs">{r.status === "running" ? "実行中" : r.status === "error" ? "失敗" : "完了"}</span>
                {r.data_kind === "sample" && <span className="rounded-full border border-warn/50 px-2 text-xs text-warn">サンプル</span>}
                <span className={`rounded-full border px-2 text-xs ${APPROVAL_TEXT[r.approval].cls}`}>{APPROVAL_TEXT[r.approval].text}</span>
              </div>
              {r.error && <p className="mt-1 text-xs text-up">{r.error}</p>}
            </button>
          ))}
        </div>
      </Section>
      {sel !== null && (
        <Section title={`研究 #${sel} の詳細`}>
          <RunDetail id={sel} onChanged={reloadList} />
        </Section>
      )}
      <p className="mt-6 text-[11px] leading-relaxed text-ink-faint" data-testid="data-credits">
        出典：米国の経済指標は FRED（セントルイス連銀）、日本の統計は政府統計の総合窓口（e-Stat）、提出書類の情報は EDINET（金融庁）。
        This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.
        このサービスは、政府統計総合窓口(e-Stat)のAPI機能を使用していますが、サービスの内容は国によって保証されたものではありません。
      </p>
    </div>
  );
}
