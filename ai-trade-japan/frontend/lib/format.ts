import type { Direction, Label, Mode, StockState } from "./types";

export function num(x: number | null | undefined, digits?: number): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const d = digits ?? (Number.isInteger(x) ? 0 : 1);
  return x.toLocaleString("ja-JP", { minimumFractionDigits: d, maximumFractionDigits: d });
}

export function yen(x: number | null | undefined): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return `${Math.round(x).toLocaleString("ja-JP")}円`;
}

export function signedYen(x: number | null | undefined): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const r = Math.round(x);
  return `${r > 0 ? "+" : ""}${r.toLocaleString("ja-JP")}円`;
}

export function pct(x: number | null | undefined, digits = 2): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return `${x > 0 ? "+" : ""}${x.toFixed(digits)}%`;
}

export function compact(x: number | null | undefined): string {
  if (x === null || x === undefined) return "—";
  if (Math.abs(x) >= 1e8) return `${(x / 1e8).toFixed(1)}億`;
  if (Math.abs(x) >= 1e4) return `${(x / 1e4).toFixed(1)}万`;
  return x.toLocaleString("ja-JP");
}

export function time(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleTimeString("ja-JP", { timeZone: "Asia/Tokyo", hour: "2-digit", minute: "2-digit" });
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("ja-JP", {
    timeZone: "Asia/Tokyo",
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** 値上がり＝赤、値下がり＝青 */
export function changeColor(x: number | null | undefined): string {
  if (!x) return "text-ink-muted";
  return x > 0 ? "text-up" : "text-down";
}

/** 買い＝緑、売り＝オレンジ */
export function dirColor(d: Direction): string {
  return d === "buy" ? "text-buy" : "text-sell";
}

export function dirLabel(d: Direction): string {
  return d === "buy" ? "買い" : "売り";
}

export function modeLabel(m: Mode): string {
  return m === "cautious" ? "慎重" : "積極";
}

export function labelClass(l: Label): string {
  if (l === "強い候補") return "bg-gold/15 text-gold border-gold/50";
  if (l === "候補") return "bg-white/[0.06] text-ink border-white/15";
  return "bg-black/20 text-ink-muted border-white/10";
}

export const STATE_TEXT: Record<StockState, string> = {
  realtime: "リアルタイム",
  delayed: "遅延データ",
  daily: "日足データ",
  eod_minute: "日次更新の分足データ",
  sample: "サンプルデータ",
  stale: "データが古い",
  error: "データ取得エラー",
  none: "未取得",
  invalid: "データ不整合",
  insufficient: "データ不足",
};

export const EXIT_TEXT: Record<string, string> = {
  take_profit: "利確",
  stop_loss: "損切",
  manual: "手動",
  close: "大引け",
};
