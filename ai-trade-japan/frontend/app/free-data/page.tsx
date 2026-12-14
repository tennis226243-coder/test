"use client";
import { useEffect, useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, ErrorBox, Loading, Section } from "@/components/ui";
import { ApiError, api, post, put } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useApi } from "@/lib/useApi";

interface KeyState {
  name: string;
  label: string;
  secret: boolean;
  where: "env" | "app" | null;
  value: string | null;
}
interface SourceInfo {
  key: string;
  name: string;
  gets: string;
  signup: string;
  terms: string | null;
}
interface FetchResult {
  source: string;
  status: "ok" | "skipped" | "error";
  message: string;
  saved: number;
}
interface FreeData {
  keys: KeyState[];
  sources: SourceInfo[];
  fetch: {
    running: boolean;
    started_at: string | null;
    finished_at: string | null;
    results: FetchResult[];
    error: string | null;
    wait_sec: number;
  };
  catalog: Record<string, { label: string; status: string; detail: string }>;
}

const WHERE: Record<string, { text: string; cls: string }> = {
  app: { text: "設定済み（アプリに保存）", cls: "border-buy/50 text-buy" },
  env: { text: "設定済み（サーバーの環境変数）", cls: "border-buy/50 text-buy" },
  none: { text: "未設定", cls: "border-white/20 text-ink-faint" },
};
const RESULT: Record<FetchResult["status"], string> = { ok: "取得しました", skipped: "未取得", error: "エラー" };

const STEPS: Record<string, string[]> = {
  FRED_API_KEY: [
    "「登録ページ」を開き、FRED のアカウントを作成してログイン",
    "「Request API Key」を押し、用途（例：個人の研究用）を書いて規約に同意",
    "表示された32文字のキーをコピーして、下の欄に貼り付け",
  ],
  ESTAT_APP_ID: [
    "「登録ページ」でメールアドレスを登録し、届いたメールから本登録",
    "ログイン後、マイページの「API機能（アプリケーションID発行）」を開く",
    "名前と URL（例：http://localhost/）を入れて発行し、ID をコピーして貼り付け",
  ],
  EDINET_API_KEY: [
    "「登録ページ」を開き、アカウントを作成（電話番号での確認がある場合があります）",
    "ログイン後に表示される API キー（Subscription Key）をコピー",
    "下の欄に貼り付け",
  ],
};

function KeyCard({ src, k, onSaved }: { src: SourceInfo; k: KeyState | undefined; onSaved: (d: FreeData) => void }) {
  const { toast } = useApp();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const where = WHERE[k?.where ?? "none"] ?? WHERE.none!;

  async function save() {
    if (!value.trim()) return toast("キーを貼り付けてください", "error");
    setBusy(true);
    try {
      onSaved(await put<FreeData>(`/free-data/keys/${src.key}`, { value }));
      setValue("");
      toast("保存しました（キーはサーバーにだけ保存され、画面には表示されません）");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "保存できませんでした", "error");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    try {
      onSaved(await api<FreeData>(`/free-data/keys/${src.key}`, { method: "DELETE" }));
      toast("アプリに保存したキーを削除しました");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "削除できませんでした", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="mt-3" testId={`free-key-${src.key}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-bold">{src.name}</p>
        <span className={`rounded-full border px-2 text-xs ${where.cls}`} data-testid={`free-key-state-${src.key}`}>
          {where.text}
        </span>
      </div>
      <p className="mt-1 text-xs text-ink-muted">取れるデータ：{src.gets}</p>
      <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs text-ink-muted">
        {(STEPS[src.key] ?? []).map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
      <div className="mt-2 flex flex-wrap gap-3 text-xs">
        <a href={src.signup} target="_blank" rel="noopener noreferrer" className="text-gold underline">
          登録ページ（公式）
        </a>
        {src.terms && (
          <a href={src.terms} target="_blank" rel="noopener noreferrer" className="text-gold underline">
            利用規約
          </a>
        )}
      </div>
      {k?.where === "env" ? (
        <p className="mt-3 text-xs text-ink-faint">サーバーの環境変数で設定されているため、ここでは変更できません。</p>
      ) : (
        <div className="mt-3 flex gap-2">
          <input
            type="password"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder={k?.where === "app" ? "新しいキーで置き換える" : "ここに貼り付け"}
            aria-label={k?.label ?? src.name}
            autoComplete="off"
            spellCheck={false}
            data-testid={`free-key-input-${src.key}`}
            className="min-h-[48px] min-w-0 flex-1 rounded-2xl border border-white/10 bg-black/30 px-3"
          />
          <Button variant="ghost" onClick={save} disabled={busy} testId={`free-key-save-${src.key}`}>
            保存
          </Button>
        </div>
      )}
      {k?.where === "app" && (
        <button type="button" onClick={remove} disabled={busy} className="mt-2 text-xs text-ink-faint underline">
          アプリに保存したキーを削除
        </button>
      )}
    </Card>
  );
}

function TablesCard({ k, onSaved }: { k: KeyState | undefined; onSaved: (d: FreeData) => void }) {
  const { toast } = useApp();
  const [value, setValue] = useState<string | null>(null);
  const shown = value ?? k?.value ?? "";
  async function save() {
    try {
      onSaved(await put<FreeData>("/free-data/keys/ESTAT_TABLES", { value: shown }));
      setValue(null);
      toast("統計表の指定を保存しました");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "保存できませんでした", "error");
    }
  }
  return (
    <Card className="mt-3" testId="free-estat-tables">
      <p className="font-bold">e-Stat で取得する統計表</p>
      <p className="mt-1 text-xs text-ink-muted">
        形式：<code>名前:統計表ID:絞り込み</code> を「;」で区切る（例 <code>JP_CPI:0003427113:cdCat01=0001</code>。形式の例で、正しい ID とは限りません）。
        統計表ID は e-Stat の画面で確認してください。ID の調べ方が分からなければ、キーを登録したあとに AI に依頼できます。
      </p>
      <div className="mt-2 flex gap-2">
        <input
          value={shown}
          onChange={(e) => setValue(e.target.value)}
          disabled={k?.where === "env"}
          aria-label="e-Stat で取得する統計表"
          spellCheck={false}
          data-testid="free-estat-tables-input"
          className="min-h-[48px] min-w-0 flex-1 rounded-2xl border border-white/10 bg-black/30 px-3 text-xs"
        />
        <Button variant="ghost" onClick={save} disabled={k?.where === "env" || !shown.trim()}>
          保存
        </Button>
      </div>
    </Card>
  );
}

export default function FreeDataPage() {
  const { toast } = useApp();
  const { data: loaded, error, reload } = useApi<FreeData>("/free-data", 5000);
  const [local, setLocal] = useState<FreeData | null>(null);
  const [starting, setStarting] = useState(false);
  useEffect(() => setLocal(null), [loaded]);
  const data = local ?? loaded;
  const updated = (d: FreeData) => setLocal(d);

  async function start() {
    setStarting(true);
    try {
      updated(await post<FreeData>("/free-data/fetch"));
      toast("取得を始めました。終わると下に結果が出ます");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "取得を始められませんでした", "error");
    } finally {
      setStarting(false);
    }
  }

  const keyOf = (n: string) => data?.keys.find((k) => k.name === n);
  const anyKey = data?.keys.some((k) => k.secret && k.where) ?? false;
  const f = data?.fetch;

  return (
    <div data-testid="page-free-data">
      <h1 className="text-lg font-extrabold">無料データの取得</h1>
      <p className="mt-1 text-xs text-ink-muted">
        公的機関の無料 API から、経済指標と提出書類の情報を取得します（研究・AI総合予測用。売買の判定は変わりません）。
        キーはご本人が登録して取得し、ここに貼り付けます。キーはサーバーにだけ保存され、画面や記録には表示されません。
      </p>

      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && (
        <>
          <Section title="1. キーを登録する">
            {data.sources.map((s) => (
              <KeyCard key={s.key} src={s} k={keyOf(s.key)} onSaved={updated} />
            ))}
            <TablesCard k={keyOf("ESTAT_TABLES")} onSaved={updated} />
          </Section>

          <Section title="2. 取得する">
            <Card>
              <Button
                onClick={start}
                disabled={starting || !!f?.running || !anyKey || (f?.wait_sec ?? 0) > 0}
                className="w-full"
                testId="free-fetch"
              >
                {f?.running ? "取得中…" : "無料データを取得する"}
              </Button>
              {!anyKey && <p className="mt-2 text-xs text-ink-faint">キーを1つ以上登録すると取得できます。</p>}
              {!f?.running && (f?.wait_sec ?? 0) > 0 && (
                <p className="mt-2 text-xs text-ink-faint">
                  提供元に負荷をかけないため、次の取得は約{Math.ceil((f?.wait_sec ?? 0) / 60)}分後にできます。
                </p>
              )}
              {f?.error && <p className="mt-2 text-xs text-up">{f.error}</p>}
              {f?.results && f.results.length > 0 && (
                <ul className="mt-3 space-y-2 text-sm" data-testid="free-fetch-results">
                  {f.results.map((r) => (
                    <li key={r.source} className="rounded-xl border border-white/10 p-2">
                      <span className="font-bold">{r.source}</span>
                      <span className={`ml-2 text-xs ${r.status === "ok" ? "text-buy" : r.status === "error" ? "text-up" : "text-ink-faint"}`}>
                        {RESULT[r.status]}（新規保存 {r.saved}件）
                      </span>
                      <p className="text-xs text-ink-muted">{r.message}</p>
                    </li>
                  ))}
                </ul>
              )}
              {f?.finished_at && <p className="mt-2 text-xs text-ink-faint">最終取得：{dateTime(f.finished_at)}</p>}
            </Card>
          </Section>

          <Section title="3. 取得済みのデータ">
            <Card className="space-y-2 text-xs text-ink-muted" testId="free-catalog">
              {Object.entries(data.catalog).map(([key, d]) => (
                <p key={key}>
                  <span className="font-bold text-ink">{d.label}</span>：{d.detail}
                </p>
              ))}
              <p>経済指標は公表された日時から後の予測にだけ使います。改定された値は、改定前の値と分けて保存します。</p>
              <p>
                株価データ（J-Quants の無料プラン：日足・12週間遅れ）は、サーバーの環境変数 JQUANTS_API_KEY と
                DATA_SOURCES=jquants で設定します（設定後にサーバーの再起動が必要）。
              </p>
            </Card>
          </Section>

          <p className="mt-6 text-[11px] leading-relaxed text-ink-faint">
            This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.
            このサービスは、政府統計総合窓口(e-Stat)のAPI機能を使用していますが、サービスの内容は国によって保証されたものではありません。
          </p>
        </>
      )}
    </div>
  );
}
