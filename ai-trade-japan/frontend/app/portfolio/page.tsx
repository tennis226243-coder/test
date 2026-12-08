"use client";
import Link from "next/link";
import { useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, Empty, ErrorBox, Loading, Section, Stat } from "@/components/ui";
import { ApiError, del, patch, post } from "@/lib/api";
import { EXIT_TEXT, changeColor, dateTime, dirColor, dirLabel, modeLabel, num, signedYen, yen } from "@/lib/format";
import type { Portfolio, Review, Trade } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { parsePositive } from "@/lib/validate";

const KEY_TEXT: Record<string, string> = {
  cautious_strong: "慎重モード「強い候補」の点数",
  cautious_candidate: "慎重モード「候補」の点数",
  aggressive_strong: "積極モード「強い候補」の点数",
  aggressive_candidate: "積極モード「候補」の点数",
  min_volume_ratio_cautious: "慎重モードの出来高倍率",
  min_rr: "必要なリスクリワード",
  max_loss_per_trade_pct: "1回の最大損失（%）",
  slippage_ticks: "見込むスリッページ（呼値）",
};

function CloseForm({ t, onDone }: { t: Trade; onDone: () => void }) {
  const { toast } = useApp();
  const [price, setPrice] = useState(String(t.current_price ?? t.entry_price));
  const [reason, setReason] = useState<"take_profit" | "stop_loss" | "manual">("manual");
  const [busy, setBusy] = useState(false);
  async function submit() {
    const p = parsePositive(price);
    if (p === null) return toast("決済価格を正しく入力してください", "error");
    setBusy(true);
    try {
      await patch(`/trades/${t.id}/close`, { exit_price: p, exit_reason: reason });
      toast("決済を記録しました");
      onDone();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "記録できませんでした", "error");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="mt-3 space-y-2 border-t border-navy-600 pt-3" data-testid="close-form">
      <div className="grid grid-cols-2 gap-2">
        <input
          className="min-h-[48px] rounded-xl border border-navy-500 bg-navy-900 px-3 tabular-nums"
          inputMode="decimal"
          aria-label="決済価格"
          value={price}
          onChange={(e) => setPrice(e.target.value)}
          data-testid="close-price"
        />
        <select
          className="min-h-[48px] rounded-xl border border-navy-500 bg-navy-900 px-3"
          aria-label="決済理由"
          value={reason}
          onChange={(e) => setReason(e.target.value as typeof reason)}
        >
          <option value="manual">手動</option>
          <option value="take_profit">利確</option>
          <option value="stop_loss">損切</option>
        </select>
      </div>
      <Button onClick={submit} disabled={busy} className="w-full" testId="close-submit">
        決済を記録
      </Button>
    </div>
  );
}

function TradeRow({ t, reload }: { t: Trade; reload: () => void }) {
  const { toast } = useApp();
  const [open, setOpen] = useState(false);
  const pnl = t.closed_at ? t.pnl : t.unrealized;
  async function remove() {
    if (!window.confirm("この取引の記録を削除しますか？")) return;
    try {
      await del(`/trades/${t.id}`);
      toast("削除しました");
      reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "削除できませんでした", "error");
    }
  }
  return (
    <li data-testid={t.closed_at ? "closed-trade" : "open-trade"} className="rounded-2xl border border-navy-600/70 bg-navy-800/80 p-3">
      <div className="flex items-start justify-between gap-2">
        <Link href={`/analysis/${t.code}`} className="min-w-0">
          <p className="truncate font-bold">
            <span className={dirColor(t.direction)}>{dirLabel(t.direction)}</span> {t.name}{" "}
            <span className="text-xs font-normal text-ink-muted">{t.code}</span>
          </p>
          <p className="text-xs tabular-nums text-ink-muted">
            {num(t.entry_price)}円 × {num(t.shares, 0)}株
            {t.exit_price !== null && ` → ${num(t.exit_price)}円（${EXIT_TEXT[t.exit_reason ?? "manual"]}）`}
          </p>
          <p className="text-[11px] text-ink-faint">
            {dateTime(t.opened_at)}
            {t.closed_at && ` 〜 ${dateTime(t.closed_at)}`}・{modeLabel(t.mode)}
          </p>
        </Link>
        <div className="text-right">
          <p className={`font-bold tabular-nums ${changeColor(pnl)}`}>{signedYen(pnl)}</p>
          <p className="text-[10px] text-ink-faint">{t.closed_at ? "確定" : "含み"}</p>
        </div>
      </div>
      {!t.closed_at && (t.planned_tp || t.planned_sl) && (
        <p className="mt-1 text-[11px] text-ink-muted">
          利確予定 <span className="text-buy">{num(t.planned_tp)}</span>・損切予定 <span className="text-sell">{num(t.planned_sl)}</span>
        </p>
      )}
      <div className="mt-2 flex gap-2">
        {!t.closed_at && (
          <Button variant="ghost" onClick={() => setOpen((v) => !v)} testId="open-close-form" className="flex-1">
            決済を記録
          </Button>
        )}
        <button type="button" onClick={remove} data-testid="delete-trade" className="min-h-[44px] rounded-lg px-3 text-xs text-ink-muted">
          削除
        </button>
      </div>
      {open && <CloseForm t={t} onDone={reload} />}
    </li>
  );
}

function ReviewCard({ r, reload }: { r: Review; reload: () => void }) {
  const { toast } = useApp();
  async function decide(id: number, action: "approve" | "reject") {
    try {
      await post(`/reviews/proposals/${id}/${action}`);
      toast(action === "approve" ? "提案を承認し、設定を変更しました" : "提案を却下しました");
      reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "操作できませんでした", "error");
    }
  }
  const s = r.stats;
  return (
    <Card testId="review">
      <p className="text-[11px] text-ink-faint">
        {dateTime(r.created_at)} 実施・{r.narrative_source === "llm" ? "AI（LLM）がまとめた文章" : "定型文"}
      </p>
      <p className="mt-2 whitespace-pre-wrap text-sm" data-testid="review-narrative">{r.narrative}</p>
      {s.n > 0 && (
        <div className="mt-3 grid grid-cols-3 gap-2 text-center">
          <Stat label="件数" value={s.n} />
          <Stat label="勝率" value={`${s.win_rate}%`} />
          <Stat label="損益" value={signedYen(s.total_pnl)} className={changeColor(s.total_pnl)} />
          <Stat label="利確で終了" value={`${s.take_profit_rate}%`} />
          <Stat label="損切で終了" value={`${s.stop_loss_rate}%`} />
          <Stat label="エントリー精度" value={s.entry_accuracy != null ? `${s.entry_accuracy}%` : "—"} />
        </div>
      )}
      {s.by_mode && (
        <div className="mt-3 text-xs text-ink-muted">
          {Object.entries(s.by_mode).map(([m, g]) => (
            <p key={m}>
              {m === "cautious" ? "慎重" : "積極"}モード：{g.n}回・勝率{g.win_rate}%・{signedYen(g.pnl)}
            </p>
          ))}
        </div>
      )}
      {r.proposals.length > 0 && (
        <div className="mt-3 space-y-2" data-testid="proposals">
          <p className="text-xs font-semibold text-gold">改善の提案（承認するまで設定は変わりません）</p>
          {r.proposals.map((p) => (
            <div key={p.id} data-testid="proposal" className="rounded-xl bg-navy-900 p-3 text-sm">
              <p className="font-semibold">
                {KEY_TEXT[p.key] ?? p.key}：{p.current_value} → {p.proposed_value}
              </p>
              <p className="mt-1 text-xs text-ink-muted">{p.reason}</p>
              {p.status === "pending" ? (
                <div className="mt-2 grid grid-cols-2 gap-2">
                  <Button onClick={() => decide(p.id, "approve")} testId="proposal-approve">承認</Button>
                  <Button variant="ghost" onClick={() => decide(p.id, "reject")} testId="proposal-reject">却下</Button>
                </div>
              ) : (
                <p className="mt-1 text-xs text-ink-faint" data-testid="proposal-status">{p.status === "approved" ? "承認済み" : "却下済み"}</p>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

export default function PortfolioPage() {
  const { version, toast, refreshStatus } = useApp();
  const pf = useApi<Portfolio>(`/portfolio/summary?v=${version}`, 30000);
  const tr = useApi<Trade[]>(`/trades?v=${version}`, 30000);
  const rv = useApi<Review[]>(`/reviews?v=${version}`);
  const [reviewing, setReviewing] = useState(false);
  const reloadAll = () => {
    void pf.reload();
    void tr.reload();
    void refreshStatus();
  };
  const openTrades = tr.data?.filter((t) => !t.closed_at) ?? [];
  const closed = tr.data?.filter((t) => t.closed_at) ?? [];

  async function runReview() {
    setReviewing(true);
    try {
      await post("/reviews", {});
      toast("反省会の結果を保存しました");
      await rv.reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "反省会を実行できませんでした", "error");
    } finally {
      setReviewing(false);
    }
  }

  return (
    <div data-testid="page-portfolio">
      {pf.error && <ErrorBox message={pf.error} onRetry={pf.reload} />}
      {!pf.data && !pf.error && <Loading />}
      {pf.data && (
        <Card testId="portfolio-summary">
          <p className="text-xs text-ink-muted">評価額（資金＋確定損益＋含み損益）</p>
          <p className="text-2xl font-extrabold tabular-nums">{yen(pf.data.equity)}</p>
          <div className="mt-3 grid grid-cols-3 gap-3">
            <Stat label="資金（設定）" value={yen(pf.data.capital)} />
            <Stat label="確定損益（累計）" value={signedYen(pf.data.realized_total)} className={changeColor(pf.data.realized_total)} testId="realized-total" />
            <Stat label="勝率" value={pf.data.win_rate !== null ? `${pf.data.win_rate}%` : "—"} testId="win-rate" />
            <Stat label="本日の確定損益" value={signedYen(pf.data.today_realized)} className={changeColor(pf.data.today_realized)} />
            <Stat label="含み損益" value={signedYen(pf.data.unrealized)} className={changeColor(pf.data.unrealized)} />
            <Stat label="決済済み" value={`${pf.data.trades_closed}件`} />
          </div>
          <p className="mt-3 text-[11px] text-ink-muted">
            資金管理：保有 {pf.data.risk.open_positions}件・連敗 {pf.data.risk.consecutive_losses}・本日の損失上限まで残り {yen(pf.data.risk.remaining_loss_budget)}
          </p>
          {!pf.data.risk.allow_new && <p className="mt-2 text-xs text-up">新規エントリー停止中：{pf.data.risk.reasons.join("／")}</p>}
        </Card>
      )}

      <Section title={`保有中（${openTrades.length}）`} testId="open-trades">
        {tr.error && <ErrorBox message={tr.error} onRetry={tr.reload} />}
        {openTrades.length === 0 ? (
          <Empty>保有中の取引はありません。分析画面の「取引を記録」から登録できます。</Empty>
        ) : (
          <ul className="space-y-2">{openTrades.map((t) => <TradeRow key={t.id} t={t} reload={reloadAll} />)}</ul>
        )}
      </Section>

      <Section title={`取引履歴（${closed.length}）`} testId="history">
        {closed.length === 0 ? <Empty>決済済みの取引はまだありません</Empty> : (
          <ul className="space-y-2">{closed.map((t) => <TradeRow key={t.id} t={t} reload={reloadAll} />)}</ul>
        )}
      </Section>

      <Section
        title="AI反省会"
        testId="reviews"
        action={
          <Button variant="ghost" onClick={runReview} disabled={reviewing} testId="run-review" className="min-h-[40px]">
            {reviewing ? "集計中…" : "反省会を実行"}
          </Button>
        }
      >
        {rv.error && <ErrorBox message={rv.error} onRetry={rv.reload} />}
        {rv.data && rv.data.length === 0 && <Empty>まだ実施していません。決済済みの取引から勝ち負けの傾向を集計します。</Empty>}
        <div className="space-y-3">{rv.data?.slice(0, 3).map((r) => <ReviewCard key={r.id} r={r} reload={rv.reload} />)}</div>
      </Section>
    </div>
  );
}
