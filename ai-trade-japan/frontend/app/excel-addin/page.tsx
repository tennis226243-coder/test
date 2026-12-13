"use client";
import Script from "next/script";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, getToken, post, setToken } from "@/lib/api";
import {
  Changes, collect, todayJst, validateConfigs, type CollectResult, type Kind, type Payload, type SheetConfig,
  type SheetData,
} from "@/lib/rssBridge";

/* Office.js（Microsoft の CDN から読み込む）の、ここで使う部分だけの型 */
interface ExcelRange {
  values: (string | number | boolean | null)[][];
  text: string[][];
  load(props: string): void;
  isNullObject?: boolean;
}
interface ExcelWorksheet {
  name: string;
  getUsedRangeOrNullObject(valuesOnly?: boolean): ExcelRange;
}
interface ExcelContext {
  workbook: {
    name: string;
    load(props: string): void;
    worksheets: {
      items: ExcelWorksheet[];
      load(props: string): void;
      getItemOrNullObject(name: string): ExcelWorksheet & { isNullObject: boolean; load(p: string): void };
    };
  };
  sync(): Promise<void>;
}
declare global {
  interface Window {
    Office?: { onReady(): Promise<{ host: string | null }> };
    Excel?: { run<T>(fn: (ctx: ExcelContext) => Promise<T>): Promise<T> };
  }
}

const STORE_KEY = "atj.excelAddin.v1";
const KINDS: { value: Kind; label: string }[] = [
  { value: "bars_1m", label: "1分足" },
  { value: "bars_1d", label: "日足" },
  { value: "quotes", label: "現在値・気配" },
];

interface Saved {
  sheets: SheetConfig[];
  interval: number;
}

function load(): Saved {
  try {
    const s = JSON.parse(window.localStorage.getItem(STORE_KEY) ?? "null") as Saved | null;
    if (s && Array.isArray(s.sheets)) return { sheets: s.sheets, interval: Math.max(3, Number(s.interval) || 5) };
  } catch {
    /* 保存できない環境では初期値 */
  }
  return { sheets: [], interval: 5 };
}

function save(s: Saved) {
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify(s));
  } catch {
    /* 保存できなくても動作は続ける */
  }
}

async function readSheets(names: string[]): Promise<Record<string, SheetData>> {
  const excel = window.Excel;
  if (!excel) throw new Error("Excel に接続されていません");
  return excel.run(async (ctx) => {
    const ranges: [string, ExcelRange, { isNullObject: boolean }][] = [];
    for (const n of names) {
      const ws = ctx.workbook.worksheets.getItemOrNullObject(n);
      const r = ws.getUsedRangeOrNullObject(true);
      r.load("values,text");
      ranges.push([n, r, ws]);
    }
    await ctx.sync();
    const out: Record<string, SheetData> = {};
    for (const [n, r, ws] of ranges) {
      if (ws.isNullObject) continue;
      out[n] = r.isNullObject ? { values: [], texts: [] } : { values: r.values, texts: r.text };
    }
    return out;
  });
}

async function sheetNames(): Promise<string[]> {
  const excel = window.Excel;
  if (!excel) return [];
  return excel.run(async (ctx) => {
    ctx.workbook.worksheets.load("items/name");
    await ctx.sync();
    return ctx.workbook.worksheets.items.map((w) => w.name);
  });
}

interface PushResult {
  saved: number;
  updated: number;
  quotes: number;
  rejected: { reason: string; count: number }[];
}

export default function ExcelAddinPage() {
  const [officeState, setOfficeState] = useState<"loading" | "excel" | "browser">("loading");
  const [names, setNames] = useState<string[]>([]);
  const [cfg, setCfg] = useState<Saved>({ sheets: [], interval: 5 });
  const [token, setTok] = useState("");
  const [check, setCheck] = useState<CollectResult | null>(null);
  const [running, setRunning] = useState(false);
  const [log, setLog] = useState<{ at: string; text: string; error?: boolean }[]>([]);
  const changes = useRef(new Changes());
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const wait = useRef(5);

  useEffect(() => {
    setCfg(load());
    setTok(getToken());
  }, []);

  const onOfficeLoaded = useCallback(() => {
    const office = window.Office;
    if (!office) return setOfficeState("browser");
    void office.onReady().then(async (info) => {
      if (info.host !== "Excel") return setOfficeState("browser");
      setOfficeState("excel");
      try {
        setNames(await sheetNames());
      } catch {
        setNames([]);
      }
    });
  }, []);

  useEffect(() => {
    // Office.js が読み込めない（Excel の外で開いた）場合
    const t = setTimeout(() => setOfficeState((s) => (s === "loading" ? "browser" : s)), 8000);
    return () => clearTimeout(t);
  }, []);

  function update(next: Saved) {
    setCfg(next);
    save(next);
  }

  function addLog(text: string, error = false) {
    const at = new Date().toLocaleTimeString("ja-JP", { hour12: false });
    setLog((l) => [{ at, text, error }, ...l].slice(0, 30));
  }

  async function runCheck() {
    const err = validateConfigs(cfg.sheets);
    if (err) return addLog(err, true);
    try {
      const data = await readSheets(cfg.sheets.map((s) => s.sheet));
      setCheck(collect(cfg.sheets, data, todayJst()));
    } catch (e) {
      addLog(`読み取れませんでした：${e instanceof Error ? e.message : String(e)}`, true);
    }
  }

  const tick = useCallback(async () => {
    try {
      const data = await readSheets(cfg.sheets.map((s) => s.sheet));
      const { payload } = collect(cfg.sheets, data, todayJst());
      const diff: Payload = changes.current.diff(payload);
      if (diff.bars.length || diff.quotes.length || diff.stocks.length) {
        const r = await post<PushResult>("/bridge/push", diff);
        changes.current.mark(diff);
        const rej = r.rejected.reduce((a, x) => a + x.count, 0);
        addLog(`送信：足 新規${r.saved}・更新${r.updated}・現在値${r.quotes}` +
          (rej ? `・受け付けられなかった行 ${rej}（${r.rejected[0]?.reason}）` : ""));
      }
      wait.current = cfg.interval;
    } catch (e) {
      addLog(e instanceof ApiError ? `サーバーが受け付けませんでした：${e.message}` : `エラー：${e instanceof Error ? e.message : String(e)}`, true);
      wait.current = Math.min(wait.current * 2, 300);
    }
  }, [cfg]);

  useEffect(() => {
    if (!running) return;
    let stop = false;
    wait.current = cfg.interval;
    const loop = async () => {
      await tick();
      if (!stop) timer.current = setTimeout(loop, wait.current * 1000);
    };
    void loop();
    return () => {
      stop = true;
      if (timer.current) clearTimeout(timer.current);
    };
  }, [running, tick, cfg.interval]);

  function start() {
    const err = validateConfigs(cfg.sheets);
    if (err) return addLog(err, true);
    changes.current = new Changes();
    setRunning(true);
    addLog(`中継を始めました（${cfg.interval}秒ごと）`);
  }

  const setSheet = (i: number, patch: Partial<SheetConfig>) =>
    update({ ...cfg, sheets: cfg.sheets.map((s, j) => (j === i ? { ...s, ...patch } : s)) });

  const input = "min-h-[40px] w-full rounded-xl border border-white/10 bg-black/30 px-2 text-sm text-ink";
  return (
    <div data-testid="page-excel-addin" className="text-sm">
      <Script src="https://appsforoffice.microsoft.com/lib/1/hosted/office.js" strategy="afterInteractive" onLoad={onOfficeLoaded} onError={() => setOfficeState("browser")} />
      <h1 className="text-base font-extrabold">RSS 中継（Excel アドイン）</h1>
      <p className="mt-1 text-xs text-ink-muted">
        開いているブックのシート（MARKETSPEED II RSS の値）を数秒ごとに読み、AI TRADE JAPAN に送ります。発注はしません。
      </p>

      {officeState === "loading" && <p className="mt-3 text-xs text-ink-faint">Excel に接続しています…</p>}
      {officeState === "browser" && (
        <div className="mt-3 rounded-2xl border border-warn/40 p-3 text-xs text-warn" data-testid="addin-outside-excel">
          このページは Excel のアドインとして開いてください（ブラウザでは Excel の値を読めません）。
          入れ方は、アプリの「API を使わない株価の取得」画面にあります。
        </div>
      )}

      {officeState === "excel" && (
        <>
          <section className="mt-3 rounded-2xl border border-white/10 p-3">
            <p className="font-bold">1. 読み取るシート</p>
            {cfg.sheets.map((s, i) => (
              <div key={i} className="mt-2 space-y-1 rounded-xl border border-white/10 p-2">
                <select value={s.sheet} onChange={(e) => setSheet(i, { sheet: e.target.value })} className={input} aria-label="シート" data-testid={`addin-sheet-${i}`}>
                  <option value="">シートを選ぶ</option>
                  {names.map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
                <select value={s.kind} onChange={(e) => setSheet(i, { kind: e.target.value as Kind })} className={input} aria-label="内容" data-testid={`addin-kind-${i}`}>
                  {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
                </select>
                {s.kind === "bars_1m" && (
                  <select value={s.barTime ?? ""} onChange={(e) => setSheet(i, { barTime: (e.target.value || undefined) as SheetConfig["barTime"] })} className={input} aria-label="時刻の意味" data-testid={`addin-bartime-${i}`}>
                    <option value="">時刻の意味を選ぶ（必須）</option>
                    <option value="start">足の開始時刻（9:00〜9:01 の足が「9:00」）</option>
                    <option value="end">足の終了時刻（9:00〜9:01 の足が「9:01」）</option>
                  </select>
                )}
                {s.kind !== "quotes" && (
                  <input value={s.code ?? ""} onChange={(e) => setSheet(i, { code: e.target.value || undefined })} placeholder="銘柄コード（シートに書いていない場合）" className={input} />
                )}
                <button type="button" className="text-xs text-ink-faint underline" disabled={running}
                  onClick={() => update({ ...cfg, sheets: cfg.sheets.filter((_, j) => j !== i) })}>
                  このシートを外す
                </button>
              </div>
            ))}
            <button type="button" disabled={running} data-testid="addin-add" className="mt-2 min-h-[40px] w-full rounded-xl bg-white/10 text-sm"
              onClick={() => update({ ...cfg, sheets: [...cfg.sheets, { sheet: "", kind: "bars_1m" }] })}>
              ＋ シートを追加
            </button>
            <button type="button" className="mt-2 text-xs text-gold underline" onClick={async () => setNames(await sheetNames())}>
              シートの一覧を読み直す
            </button>
            <label className="mt-3 block text-xs text-ink-muted">
              読み取りの間隔（秒・3以上）
              <input type="number" min={3} value={cfg.interval} disabled={running}
                onChange={(e) => update({ ...cfg, interval: Math.max(3, Number(e.target.value) || 5) })} className={input} />
            </label>
          </section>

          <section className="mt-3 rounded-2xl border border-white/10 p-3">
            <p className="font-bold">2. 合言葉</p>
            <p className="mt-1 text-xs text-ink-muted">サーバーの合言葉（APP_ACCESS_TOKEN）。この Excel の中にだけ保存されます。アドインからの送信には合言葉が必要です。</p>
            <div className="mt-2 flex gap-2">
              <input type="password" value={token} onChange={(e) => setTok(e.target.value)} autoComplete="off" className={input} aria-label="合言葉" />
              <button type="button" className="shrink-0 rounded-xl bg-white/10 px-3" onClick={() => { setToken(token.trim()); addLog(token.trim() ? "合言葉を保存しました" : "合言葉を消去しました"); }}>
                保存
              </button>
            </div>
          </section>

          <section className="mt-3 rounded-2xl border border-white/10 p-3">
            <p className="font-bold">3. 確認して中継する</p>
            <div className="mt-2 grid grid-cols-2 gap-2">
              <button type="button" onClick={runCheck} disabled={running} data-testid="addin-check-btn" className="min-h-[44px] rounded-xl bg-white/10">
                読み取りを確認
              </button>
              {running ? (
                <button type="button" onClick={() => { setRunning(false); addLog("中継を止めました"); }} className="min-h-[44px] rounded-xl bg-up/90 font-bold text-white">
                  中継を止める
                </button>
              ) : (
                <button type="button" onClick={start} data-testid="addin-start" className="btn-gold min-h-[44px] rounded-xl font-bold">
                  中継を始める
                </button>
              )}
            </div>
            {check && (
              <ul className="mt-2 space-y-1 text-xs text-ink-muted" data-testid="addin-check">
                {check.report.map((r) => (
                  <li key={r.sheet}>
                    「{r.sheet}」：読み取り {r.read}行・読めなかった行 {r.skipped}
                    {r.hint && <span className="block text-ink-faint">{r.hint}</span>}
                  </li>
                ))}
                <li>合計：足 {check.payload.bars.length}行・現在値 {check.payload.quotes.length}件（送信していません）</li>
              </ul>
            )}
            <ul className="mt-2 max-h-48 space-y-0.5 overflow-y-auto text-xs" data-testid="addin-log">
              {log.map((l, i) => (
                <li key={i} className={l.error ? "text-up" : "text-ink-muted"}>
                  {l.at} {l.text}
                </li>
              ))}
            </ul>
          </section>
          <p className="mt-3 text-[11px] text-ink-faint">
            Excel を閉じる・MARKETSPEED II が切断するなどで値が変わらなくなると、同じ値は送りません。アプリでは受信が止まると「データが古い」と表示されます。
            RSS の利用条件は、ご自身で確認してください。
          </p>
        </>
      )}
    </div>
  );
}
