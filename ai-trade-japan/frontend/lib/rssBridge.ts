/**
 * Excel アドイン（MARKETSPEED II RSS の中継）の読み取り処理。Excel・画面に依存しない部分だけを置き、単体テストで確かめる。
 * Python 版（bridge/rss_bridge.py）と同じ規則：見出しの行から下を足として読む。「銘柄コード | 7203」の行があれば
 * そこから下はその銘柄。1分足の時刻は「足の開始時刻」にそろえる。時刻がない現在値は送らない。
 */

export type Cell = string | number | boolean | null | undefined;
export type Kind = "bars_1m" | "bars_1d" | "quotes";
export type BarTime = "start" | "end";

export interface SheetConfig {
  sheet: string;
  kind: Kind;
  barTime?: BarTime;
  code?: string;
}

export interface PushBar {
  code: string;
  tf: "1m" | "1d";
  t: string; // 足の開始時刻（日本時間・タイムゾーンなし）例 2026-12-08T09:00:00
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
  va: number | null;
}

export interface PushQuote {
  code: string;
  price: number;
  prev_close: number | null;
  bid: number | null;
  ask: number | null;
  as_of: string;
}

export interface Payload {
  bars: PushBar[];
  quotes: PushQuote[];
  stocks: { code: string; name: string }[];
}

const ALIASES: Record<string, string[]> = {
  code: ["銘柄コード", "コード", "code"],
  name: ["銘柄名称", "銘柄名", "name"],
  date: ["日付", "年月日", "date"],
  time: ["時刻", "時間", "time"],
  o: ["始値", "open"],
  h: ["高値", "high"],
  l: ["安値", "low"],
  c: ["終値", "close"],
  v: ["出来高", "volume"],
  va: ["売買代金"],
  price: ["現在値", "price"],
  prev_close: ["前日終値"],
  ask: ["最良売気配値", "売気配"],
  bid: ["最良買気配値", "買気配"],
  qtime: ["現在値詳細時刻", "現在値時刻"],
};
const INDEX_CODES = ["N225", "TOPIX"];

const norm = (s: Cell) => String(s ?? "").replace(/[\s　()（）]/g, "").toLowerCase();
const LOOKUP = new Map<string, string>();
for (const [k, al] of Object.entries(ALIASES)) for (const a of al) LOOKUP.set(norm(a), k);

export function headerMap(cells: Cell[]): Record<string, number> {
  const out: Record<string, number> = {};
  cells.forEach((c, i) => {
    const k = LOOKUP.get(norm(c));
    if (k && !(k in out)) out[k] = i;
  });
  return out;
}

export function normCode(raw: Cell): string | null {
  if (raw === null || raw === undefined || raw === "") return null;
  let s = typeof raw === "number" && Number.isInteger(raw) ? String(raw) : String(raw);
  s = s.trim().toUpperCase().replace(/\.(T|JP|TSE)$/, "");
  return INDEX_CODES.includes(s) || /^[0-9][0-9A-Z]{3}$/.test(s) ? s : null;
}

export function num(raw: Cell): number | null {
  if (raw === null || raw === undefined || typeof raw === "boolean") return null;
  const x = typeof raw === "number" ? raw : Number(String(raw).trim().replace(/,/g, ""));
  return String(raw).trim() === "" || !Number.isFinite(x) ? null : x;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** 日付（"2026/12/08" などの文字列、または Excel のシリアル値）を YYYY-MM-DD にする。 */
export function asDate(raw: Cell, text?: string): string | null {
  for (const v of [text, raw]) {
    if (typeof v === "string") {
      const m = v.trim().match(/^(\d{4})[/\-.年](\d{1,2})[/\-.月](\d{1,2})/);
      if (m) {
        const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
        const dt = new Date(Date.UTC(y, mo - 1, d));
        if (dt.getUTCMonth() === mo - 1 && dt.getUTCDate() === d) return `${y}-${pad(mo)}-${pad(d)}`;
      }
    }
  }
  if (typeof raw === "number" && raw >= 1 && raw < 2958466) {
    const dt = new Date(Math.round((Math.floor(raw) - 25569) * 86400000)); // Excel の 1900 年基準
    return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())}`;
  }
  return null;
}

/** 時刻（"9:01" "09:01:30"、または Excel の時刻＝1日に対する割合）を HH:MM:SS にする。 */
export function asTime(raw: Cell, text?: string): string | null {
  for (const v of [text, raw]) {
    if (typeof v === "string") {
      const m = v.trim().match(/(?:^|\s)(\d{1,2}):(\d{2})(?::(\d{2}))?$/) ?? v.trim().match(/^(\d{1,2}):(\d{2})(?::(\d{2}))?/);
      if (m && Number(m[1]) < 24 && Number(m[2]) < 60) return `${pad(Number(m[1]))}:${m[2]}:${pad(Number(m[3] ?? 0))}`;
    }
  }
  if (typeof raw === "number" && raw >= 0) {
    const frac = raw - Math.floor(raw);
    const sec = Math.round(frac * 86400) % 86400;
    return `${pad(Math.floor(sec / 3600))}:${pad(Math.floor(sec / 60) % 60)}:${pad(sec % 60)}`;
  }
  return null;
}

function addMinutes(date: string, time: string, minutes: number): string {
  const [y, mo, d] = date.split("-").map(Number) as [number, number, number];
  const [h, mi, s] = time.split(":").map(Number) as [number, number, number];
  const dt = new Date(Date.UTC(y, mo - 1, d, h, mi + minutes, s));
  return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())}T${pad(dt.getUTCHours())}:${pad(dt.getUTCMinutes())}:${pad(dt.getUTCSeconds())}`;
}

const blank = (cells: Cell[]) => cells.every((c) => c === null || c === undefined || String(c).trim() === "");

export interface Parsed<T> {
  items: T[];
  names: Record<string, string>;
  skipped: number;
}

/** 足の表を読む。texts は Excel の表示文字列（日付・時刻の読み取りに使う。なければ値だけで読む）。 */
export function parseBars(rows: Cell[][], tf: "1m" | "1d", barTime: BarTime | undefined, defaultCode?: string,
  texts?: string[][]): Parsed<PushBar> {
  const items: PushBar[] = [];
  const names: Record<string, string> = {};
  let hm: Record<string, number> | null = null;
  let code: string | null = defaultCode ? normCode(defaultCode) : null;
  let skipped = 0;
  rows.forEach((cells, r) => {
    const cand = headerMap(cells);
    if (["o", "h", "l", "c", "date"].every((k) => k in cand)) {
      hm = cand;
      return;
    }
    if ("code" in cand && Object.keys(cand).length <= 2 && !("o" in cand) && !("c" in cand)) {
      const rest = cells.slice((cand.code ?? 0) + 1).filter((c) => !(c === null || c === undefined || String(c).trim() === ""));
      const c = normCode(rest[0]);
      if (c) {
        code = c;
        if (rest.length > 1 && num(rest[1]) === null) names[c] = String(rest[1]).trim();
      }
      return;
    }
    if (!hm || blank(cells)) return;
    const m: Record<string, number> = hm;
    const cell = (k: string) => (k in m ? cells[m[k]!] : undefined);
    const txt = (k: string) => (k in m ? texts?.[r]?.[m[k]!] : undefined);
    const c = "code" in m ? normCode(cell("code")) : code;
    const d = asDate(cell("date"), txt("date"));
    const vals = ["o", "h", "l", "c", "v"].map((k) => num(cell(k)));
    if (!c || !d || vals.some((x) => x === null)) {
      skipped++; // 約定のない足（空欄）など
      return;
    }
    let t: string;
    if (tf === "1m") {
      const tm = asTime(cell("time"), txt("time"));
      if (!tm) {
        skipped++;
        return;
      }
      t = addMinutes(d, tm, barTime === "end" ? -1 : 0);
    } else {
      t = `${d}T00:00:00`;
    }
    if ("name" in m && cell("name")) names[c] ??= String(cell("name")).trim();
    const [o, h, l, cl, v] = vals as number[];
    items.push({ code: c, tf, t, o: o!, h: h!, l: l!, c: cl!, v: v!, va: num(cell("va")) });
  });
  return { items, names, skipped };
}

/** 現在値の表を読む。today は日本時間の今日（YYYY-MM-DD）。 */
export function parseQuotes(rows: Cell[][], today: string, texts?: string[][]): Parsed<PushQuote> {
  const items: PushQuote[] = [];
  const names: Record<string, string> = {};
  let hm: Record<string, number> | null = null;
  let skipped = 0;
  rows.forEach((cells, r) => {
    const cand = headerMap(cells);
    if ("code" in cand && "price" in cand) {
      hm = cand;
      return;
    }
    if (!hm || blank(cells)) return;
    const m: Record<string, number> = hm;
    const cell = (k: string) => (k in m ? cells[m[k]!] : undefined);
    const code = normCode(cell("code"));
    const price = num(cell("price"));
    const tm = "qtime" in m ? asTime(cell("qtime"), texts?.[r]?.[m.qtime!]) : null;
    if (!code || price === null || !tm) {
      skipped++;
      return;
    }
    if (cell("name")) names[code] = String(cell("name")).trim();
    items.push({ code, price, prev_close: num(cell("prev_close")), bid: num(cell("bid")), ask: num(cell("ask")),
      as_of: `${today}T${tm}` });
  });
  return { items, names, skipped };
}

/** 1分足の時刻が「開始」か「終了」かの目安。 */
export function barTimeHint(bars: PushBar[]): string {
  const first = new Map<string, string>();
  for (const b of bars) {
    if (b.tf !== "1m") continue;
    const day = b.t.slice(0, 10);
    const tm = b.t.slice(11, 16);
    if (!first.has(day) || tm < first.get(day)!) first.set(day, tm);
  }
  if (first.size === 0) return "1分足が読めていません";
  const starts = [...new Set(first.values())].sort();
  if (starts.includes("09:00")) return "各日の最初の足が 09:00（開始時刻）です。「足の開始時刻」の設定で正しいと考えられます";
  if (starts.includes("08:59")) return "各日の最初の足が 08:59 になりました。時刻の意味を「足の開始時刻」に直してください";
  return `各日の最初の足の時刻：${starts.slice(0, 5).join(", ")}（取引の多い銘柄なら 09:00 になるはずです。09:01 なら「足の終了時刻」に直してください）`;
}

/** 前回送った値と同じものは送らない（Excel が止まっているときに同じ値を送り続けない）。 */
export class Changes {
  private sent = new Map<string, string>();

  diff(p: Payload): Payload {
    return {
      bars: p.bars.filter((b) => this.sent.get(`b|${b.code}|${b.tf}|${b.t}`) !== JSON.stringify([b.o, b.h, b.l, b.c, b.v, b.va])),
      quotes: p.quotes.filter((q) => this.sent.get(`q|${q.code}`) !== JSON.stringify([q.price, q.bid, q.ask, q.as_of])),
      stocks: p.stocks.filter((s) => this.sent.get(`s|${s.code}`) !== s.name),
    };
  }

  mark(p: Payload): void {
    for (const b of p.bars) this.sent.set(`b|${b.code}|${b.tf}|${b.t}`, JSON.stringify([b.o, b.h, b.l, b.c, b.v, b.va]));
    for (const q of p.quotes) this.sent.set(`q|${q.code}`, JSON.stringify([q.price, q.bid, q.ask, q.as_of]));
    for (const s of p.stocks) this.sent.set(`s|${s.code}`, s.name);
  }
}

export interface SheetData {
  values: Cell[][];
  texts?: string[][];
}

export interface CollectResult {
  payload: Payload;
  report: { sheet: string; kind: Kind; read: number; skipped: number; hint?: string }[];
}

/** 設定したシートを読み、送る内容を作る。 */
export function collect(configs: SheetConfig[], data: Record<string, SheetData>, today: string): CollectResult {
  const payload: Payload = { bars: [], quotes: [], stocks: [] };
  const names: Record<string, string> = {};
  const report: CollectResult["report"] = [];
  for (const s of configs) {
    const d = data[s.sheet];
    if (!d) {
      report.push({ sheet: s.sheet, kind: s.kind, read: 0, skipped: 0, hint: "シートが見つかりません" });
      continue;
    }
    if (s.kind === "quotes") {
      const r = parseQuotes(d.values, today, d.texts);
      payload.quotes.push(...r.items);
      Object.assign(names, r.names);
      report.push({ sheet: s.sheet, kind: s.kind, read: r.items.length, skipped: r.skipped });
    } else {
      const tf = s.kind === "bars_1m" ? "1m" : "1d";
      const r = parseBars(d.values, tf, s.barTime, s.code, d.texts);
      payload.bars.push(...r.items);
      Object.assign(names, r.names);
      report.push({ sheet: s.sheet, kind: s.kind, read: r.items.length, skipped: r.skipped,
        hint: tf === "1m" ? barTimeHint(r.items) : undefined });
    }
  }
  payload.stocks = Object.entries(names).map(([code, name]) => ({ code, name }));
  return { payload, report };
}

/** 設定の確認。問題があれば日本語のメッセージを返す。 */
export function validateConfigs(configs: SheetConfig[]): string | null {
  if (configs.length === 0) return "読み取るシートを1つ以上追加してください";
  for (const c of configs) {
    if (!c.sheet) return "シートを選んでください";
    if (c.kind === "bars_1m" && c.barTime !== "start" && c.barTime !== "end") {
      return `「${c.sheet}」：1分足の時刻が足の「開始」か「終了」かを選んでください`;
    }
    if (c.code && !normCode(c.code)) return `「${c.sheet}」：銘柄コードの形式が正しくありません`;
  }
  return null;
}

/** 日本時間の今日（YYYY-MM-DD）。 */
export function todayJst(now: Date = new Date()): string {
  const d = new Date(now.getTime() + 9 * 3600000);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}
