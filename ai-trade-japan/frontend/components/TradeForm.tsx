"use client";
import { useState } from "react";
import { ApiError, post } from "@/lib/api";
import type { Direction, Mode, Trade } from "@/lib/types";
import { parsePositive } from "@/lib/validate";
import { useApp } from "./AppContext";
import { Button, Card } from "./ui";

export interface TradeDefaults {
  direction: Direction;
  entry_price: number;
  shares: number;
  planned_entry_low?: number;
  planned_entry_high?: number;
  planned_tp?: number;
  planned_sl?: number;
  mode?: Mode;
}

/** 実際に発注した取引を記録する（このアプリは発注しない） */
export function TradeForm({ code, shortable, defaults, onDone }: { code: string; shortable: boolean; defaults: TradeDefaults; onDone: (t: Trade) => void }) {
  const { toast } = useApp();
  const [direction, setDirection] = useState<Direction>(defaults.direction === "sell" && !shortable ? "buy" : defaults.direction);
  const [price, setPrice] = useState(String(defaults.entry_price));
  const [shares, setShares] = useState(String(defaults.shares));
  const [tp, setTp] = useState(defaults.planned_tp ? String(defaults.planned_tp) : "");
  const [sl, setSl] = useState(defaults.planned_sl ? String(defaults.planned_sl) : "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    const p = parsePositive(price);
    const s = parsePositive(shares);
    if (p === null) return setErr("約定価格を正しく入力してください");
    if (s === null || s % 100 !== 0) return setErr("株数は100株単位で入力してください");
    const tpv = tp ? parsePositive(tp) : null;
    const slv = sl ? parsePositive(sl) : null;
    if ((tp && tpv === null) || (sl && slv === null)) return setErr("利確・損切の価格を正しく入力してください");
    setErr(null);
    setBusy(true);
    try {
      const t = await post<Trade>("/trades", {
        code,
        direction,
        entry_price: p,
        shares: s,
        mode: defaults.mode,
        planned_entry_low: defaults.planned_entry_low,
        planned_entry_high: defaults.planned_entry_high,
        planned_tp: tpv ?? undefined,
        planned_sl: slv ?? undefined,
      });
      toast("取引を記録しました");
      onDone(t);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "記録できませんでした");
    } finally {
      setBusy(false);
    }
  }

  const field = "min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 tabular-nums";
  return (
    <Card testId="trade-form">
      <p className="mb-3 text-xs text-ink-muted">証券会社で約定した内容を入力してください。</p>
      <div className="mb-3 grid grid-cols-2 gap-2">
        {(["buy", "sell"] as const).map((d) => (
          <button
            key={d}
            type="button"
            disabled={d === "sell" && !shortable}
            onClick={() => setDirection(d)}
            data-testid={`trade-dir-${d}`}
            className={`min-h-[48px] rounded-xl text-sm font-bold disabled:opacity-30 ${
              direction === d ? (d === "buy" ? "bg-buy text-abyss" : "bg-sell text-abyss") : "bg-white/[0.06] text-ink-muted"
            }`}
          >
            {d === "buy" ? "買い" : shortable ? "売り（空売り）" : "売り（貸借不可）"}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3 text-xs text-ink-muted">
        <label>
          約定価格
          <input className={field} inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} data-testid="trade-price" />
        </label>
        <label>
          株数
          <input className={field} inputMode="numeric" value={shares} onChange={(e) => setShares(e.target.value)} data-testid="trade-shares" />
        </label>
        <label>
          利確予定
          <input className={field} inputMode="decimal" value={tp} onChange={(e) => setTp(e.target.value)} />
        </label>
        <label>
          損切予定
          <input className={field} inputMode="decimal" value={sl} onChange={(e) => setSl(e.target.value)} />
        </label>
      </div>
      {err && <p role="alert" className="mt-2 text-sm text-up">{err}</p>}
      <Button onClick={submit} disabled={busy} className="mt-3 w-full" testId="trade-submit">
        {busy ? "記録中…" : "記録する"}
      </Button>
    </Card>
  );
}
