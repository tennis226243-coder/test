"use client";
import { useEffect, useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, Empty, ErrorBox, Loading, Section } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface Range {
  rows: number;
  from: string;
  to: string;
}
interface StockRow {
  code: string;
  name: string;
  daily: Range | null;
  minute: Range | null;
  received_at: string | null;
}
interface ImportSummary {
  enabled: boolean;
  stocks: StockRow[];
}
interface BridgeStatus {
  enabled: boolean;
  auth_required: boolean;
  state: string;
  message: string;
  last_received: string | null;
  stocks: StockRow[];
}
interface Rejected {
  reason: string;
  count: number;
  first_row: number | null;
}
interface ImportResult {
  saved: number;
  updated: number;
  codes: string[];
  rejected: Rejected[];
  message: string;
}

const MAX_BYTES = 10 * 1024 * 1024;
const STATE: Record<string, { text: string; cls: string }> = {
  realtime: { text: "中継中", cls: "border-buy/50 text-buy" },
  stale: { text: "中継が止まっています", cls: "border-warn/60 text-warn" },
  none: { text: "未受信", cls: "border-white/20 text-ink-faint" },
};

function day(s: string) {
  return s.slice(0, 10).replaceAll("-", "/");
}

function ranges(s: StockRow) {
  return (
    <>
      {s.daily && <span className="block">日足 {s.daily.rows}本（{day(s.daily.from)}〜{day(s.daily.to)}）</span>}
      {s.minute && (
        <span className="block">
          1分足 {s.minute.rows}本（{dateTime(s.minute.from)}〜{dateTime(s.minute.to)}）
        </span>
      )}
    </>
  );
}

function readBase64(f: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).replace(/^data:[^,]*,/, ""));
    r.onerror = () => reject(new Error("ファイルを読み込めませんでした"));
    r.readAsDataURL(f);
  });
}

function CsvImport({ summary, reload }: { summary: ImportSummary; reload: () => Promise<void> }) {
  const { toast } = useApp();
  const [file, setFile] = useState<File | null>(null);
  const [tf, setTf] = useState<"1d" | "1m">("1d");
  const [basis, setBasis] = useState<"start" | "end" | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [market, setMarket] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);

  async function submit() {
    if (!file) return toast("CSV ファイルを選んでください", "error");
    if (file.size > MAX_BYTES) return toast("ファイルが大きすぎます（10MB まで）", "error");
    if (tf === "1m" && !basis) return toast("1分足の時刻が足の「開始」か「終了」かを選んでください", "error");
    setBusy(true);
    setResult(null);
    try {
      const content_b64 = await readBase64(file);
      const r = await post<ImportResult>("/import/csv", {
        filename: file.name,
        content_b64,
        tf,
        time_basis: tf === "1m" ? basis : null,
        code: code.trim() || null,
        name: name.trim() || null,
        market: market || null,
      });
      setResult(r);
      toast(r.saved || r.updated ? "取り込みました" : "取り込める行がありませんでした", r.saved || r.updated ? "info" : "error");
      await reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "取り込めませんでした", "error");
    } finally {
      setBusy(false);
    }
  }

  async function remove(c: string) {
    try {
      await api(`/import/csv/${encodeURIComponent(c)}`, { method: "DELETE" });
      toast(`${c} の取り込みデータを削除しました`);
      await reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "削除できませんでした", "error");
    }
  }

  const radio = "flex min-h-[44px] items-center gap-2 rounded-xl border px-3 text-sm";
  return (
    <>
      <Card testId="csv-import">
        <p className="text-xs text-ink-muted">
          証券会社の画面などから書き出した株価の CSV を取り込みます。見出しの行に「日付・始値・高値・安値・終値・出来高」（1分足は「時刻」も）が必要です。
          文字コードは UTF-8 / Shift_JIS のどちらでも読めます。取り込んだデータは「手動取り込み」として扱い、リアルタイムとは表示しません。
        </p>
        {!summary.enabled && (
          <p className="mt-2 rounded-xl border border-warn/40 p-2 text-xs text-warn" data-testid="csv-disabled">
            サーバーの DATA_SOURCES に csv が入っていないため、取り込んだデータはまだ判定・チャートに使われません（設定後にサーバーの再起動が必要）。
          </p>
        )}
        <label className="mt-3 block text-xs text-ink-muted">
          CSV ファイル
          <input
            type="file"
            accept=".csv,.txt,text/csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            data-testid="csv-file"
            className="mt-1 block w-full text-sm text-ink file:mr-3 file:min-h-[44px] file:rounded-xl file:border-0 file:bg-white/10 file:px-3 file:text-ink"
          />
        </label>
        <p className="mt-3 text-xs text-ink-muted">足の種類</p>
        <div className="mt-1 grid grid-cols-2 gap-2" role="radiogroup" aria-label="足の種類">
          {(["1d", "1m"] as const).map((v) => (
            <label key={v} className={`${radio} ${tf === v ? "border-gold text-gold" : "border-white/15"}`}>
              <input type="radio" name="tf" checked={tf === v} onChange={() => setTf(v)} data-testid={`csv-tf-${v}`} />
              {v === "1d" ? "日足" : "1分足"}
            </label>
          ))}
        </div>
        {tf === "1m" && (
          <>
            <p className="mt-3 text-xs text-ink-muted">ファイルの時刻の意味（例：9:00〜9:01 の足が「9:00」なら開始、「9:01」なら終了）</p>
            <div className="mt-1 grid grid-cols-2 gap-2" role="radiogroup" aria-label="時刻の意味">
              {(["start", "end"] as const).map((v) => (
                <label key={v} className={`${radio} ${basis === v ? "border-gold text-gold" : "border-white/15"}`}>
                  <input type="radio" name="basis" checked={basis === v} onChange={() => setBasis(v)} data-testid={`csv-basis-${v}`} />
                  {v === "start" ? "足の開始時刻" : "足の終了時刻"}
                </label>
              ))}
            </div>
          </>
        )}
        <div className="mt-3 grid grid-cols-2 gap-2">
          <label className="text-xs text-ink-muted">
            銘柄コード（ファイルに列がなければ必須）
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              inputMode="text"
              placeholder="例 7203"
              data-testid="csv-code"
              className="mt-1 min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 text-ink"
            />
          </label>
          <label className="text-xs text-ink-muted">
            銘柄名（任意）
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              data-testid="csv-name"
              className="mt-1 min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 text-ink"
            />
          </label>
        </div>
        <label className="mt-2 block text-xs text-ink-muted">
          市場区分（任意）
          <select
            value={market}
            onChange={(e) => setMarket(e.target.value)}
            className="mt-1 min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 text-ink"
          >
            <option value="">指定しない（不明）</option>
            <option value="プライム">プライム</option>
            <option value="スタンダード">スタンダード</option>
            <option value="グロース">グロース</option>
          </select>
        </label>
        <Button onClick={submit} disabled={busy || !file} className="mt-3 w-full" testId="csv-submit">
          {busy ? "取り込み中…" : "取り込む"}
        </Button>
        {result && (
          <div className="mt-3 text-xs" data-testid="csv-result">
            <p className="text-ink">{result.message}</p>
            {result.rejected.length > 0 && (
              <ul className="mt-1 space-y-0.5 text-ink-muted">
                {result.rejected.map((r) => (
                  <li key={r.reason}>
                    取り込まなかった行：{r.reason} … {r.count}行{r.first_row ? `（最初は ${r.first_row}行目）` : ""}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Card>

      <div className="mt-3 space-y-2" data-testid="csv-list">
        {summary.stocks.length === 0 && <Empty>まだ取り込んでいません</Empty>}
        {summary.stocks.map((s) => (
          <Card key={s.code} className="text-xs text-ink-muted">
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="text-sm font-bold text-ink">
                  {s.name || "名称未設定"}（{s.code}）
                </p>
                {ranges(s)}
                {s.received_at && <span className="block text-ink-faint">取り込み日時 {dateTime(s.received_at)}</span>}
              </div>
              <button type="button" onClick={() => remove(s.code)} className="min-h-[44px] shrink-0 px-2 text-ink-faint underline">
                削除
              </button>
            </div>
          </Card>
        ))}
      </div>
    </>
  );
}

function Bridge({ st }: { st: BridgeStatus }) {
  const badge = STATE[st.state] ?? STATE.none!;
  const [https, setHttps] = useState(true);
  useEffect(() => setHttps(window.location.protocol === "https:"), []);
  return (
    <>
      <Card testId="bridge-status">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-bold">楽天証券 MARKETSPEED II RSS</p>
          <span className={`rounded-full border px-2 text-xs ${badge.cls}`} data-testid="bridge-state">
            {st.enabled ? badge.text : "未設定"}
          </span>
        </div>
        <p className="mt-1 text-xs text-ink-muted">
          {st.enabled ? st.message : "サーバーの DATA_SOURCES に rss が入っていないため、中継を受け付けていません。"}
        </p>
        <p className="mt-3 text-xs font-bold text-ink">共通の準備</p>
        <ol className="mt-1 list-decimal space-y-1 pl-5 text-xs text-ink-muted">
          <li>楽天証券の口座で MARKETSPEED II をインストールし、ログインして RSS を有効にする（Windows・Excel が必要）</li>
          <li>Excel に、1分足・日足・現在値を表示するシートを作る（RSS の関数で。見出しの行に「日付・時刻・始値・高値・安値・終値・出来高」を含める）</li>
          <li>サーバーの DATA_SOURCES に rss を入れて再起動する</li>
        </ol>

        <p className="mt-4 text-xs font-bold text-ink">方法1：Excel アドイン（HTML 製・Python 不要）</p>
        <ol className="mt-1 list-decimal space-y-1 pl-5 text-xs text-ink-muted" data-testid="addin-steps">
          <li>このアプリを https で公開しておく（Excel のアドインは https のページしか開けません）。サーバーに合言葉（APP_ACCESS_TOKEN）を設定する（アドインからの送信には必須）</li>
          <li>下の「アドインのマニフェスト」を保存し、PC の共有フォルダー（例 C:\AddinCatalog を共有したもの）に置く</li>
          <li>Excel の「ファイル → オプション → トラスト センター → トラスト センターの設定 → 信頼できるアドイン カタログ」に共有フォルダーのパス（例 \\PC名\AddinCatalog）を追加し、「メニューに表示する」にチェックして Excel を再起動する</li>
          <li>「挿入 → アドイン（個人用アドイン）→ 共有フォルダー」から「AI TRADE JAPAN RSS 中継」を追加する（Excel のバージョンにより表示名が少し違います）</li>
          <li>右側に出た画面で、読み取るシートと合言葉を設定し、「読み取りを確認」→「中継を始める」</li>
        </ol>
        <div className="mt-2 flex flex-wrap gap-3 text-xs">
          <a href="/excel-addin/manifest.xml" download className="text-gold underline" data-testid="addin-manifest">
            アドインのマニフェスト（ai-trade-japan-rss.xml）
          </a>
        </div>
        {!https && (
          <p className="mt-2 text-xs text-warn">今は https で開いていないため、この URL のままではアドインとして読み込めません。</p>
        )}

        <p className="mt-4 text-xs font-bold text-ink">方法2：Python の中継プログラム</p>
        <ol className="mt-1 list-decimal space-y-1 pl-5 text-xs text-ink-muted">
          <li>同じ PC に Python 3.10 以降を入れ、<code>pip install pywin32</code> を実行する</li>
          <li>下の2つのファイルを保存し、設定の見本を <code>rss_bridge.ini</code> という名前で保存して中身を合わせる</li>
          <li>
            <code>python rss_bridge.py --check</code> で読み取りを確認してから、<code>python rss_bridge.py</code> で中継を始める
          </li>
          <li>{st.auth_required ? "合言葉は PC の環境変数 ATJ_TOKEN に入れる" : "別の PC から送る場合は、サーバーに合言葉の設定が必要"}</li>
        </ol>
        <div className="mt-2 flex flex-wrap gap-3 text-xs">
          <a href="/api/bridge/files/rss_bridge.py" download className="text-gold underline" data-testid="bridge-download">
            中継プログラム（rss_bridge.py）
          </a>
          <a href="/api/bridge/files/rss_bridge.example.ini" download className="text-gold underline">
            設定の見本（rss_bridge.example.ini）
          </a>
        </div>
        <p className="mt-3 text-xs text-ink-faint">
          RSS で取得したデータの利用条件（個人利用・第三者への提供の禁止など）は、ご自身で確認してください。中継が止まると「データが古い」と表示され、新しい候補は出ません。
          形成中の1分足は使いません。
        </p>
      </Card>
      {st.stocks.length > 0 && (
        <div className="mt-3 space-y-2">
          {st.stocks.map((s) => (
            <Card key={s.code} className="text-xs text-ink-muted">
              <p className="text-sm font-bold text-ink">
                {s.name || "名称未設定"}（{s.code}）
              </p>
              {ranges(s)}
              {s.received_at && <span className="block text-ink-faint">最終受信 {dateTime(s.received_at)}</span>}
            </Card>
          ))}
        </div>
      )}
    </>
  );
}

export default function ImportPage() {
  const summary = useApi<ImportSummary>("/import/summary");
  const bridge = useApi<BridgeStatus>("/bridge/status", 10000);
  return (
    <div data-testid="page-import">
      <h1 className="text-lg font-extrabold">API を使わない株価の取得</h1>
      <p className="mt-1 text-xs text-ink-muted">
        ご自身の証券会社の機能で得た株価を使います。Web サイトから自動で集めること（スクレイピング）はしません。
      </p>
      <Section title="CSV を取り込む（手動）">
        {summary.error && <ErrorBox message={summary.error} onRetry={summary.reload} />}
        {!summary.data && !summary.error && <Loading />}
        {summary.data && <CsvImport summary={summary.data} reload={summary.reload} />}
      </Section>
      <Section title="Excel（RSS）から中継する（リアルタイム）">
        {bridge.error && <ErrorBox message={bridge.error} onRetry={bridge.reload} />}
        {!bridge.data && !bridge.error && <Loading />}
        {bridge.data && <Bridge st={bridge.data} />}
      </Section>
    </div>
  );
}
