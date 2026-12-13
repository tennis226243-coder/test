"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "@/components/AppContext";
import { StateChip } from "@/components/DataStatusBadge";
import { Button, Card } from "@/components/ui";
import { api, ApiError, post } from "@/lib/api";
import { dateTime, STATE_TEXT } from "@/lib/format";
import type { DataKindResult, DataStatusResponse, RefreshRun, StockState } from "@/lib/types";

const POLL_MS = 1000;
const CLIENT_TIMEOUT_MS = 6 * 60 * 1000; // サーバー側の上限（5分）より少し長く待つ

const RUN_TEXT: Record<RefreshRun["status"], string> = {
  running: "更新中",
  done: "完了",
  partial: "一部失敗",
  error: "失敗",
};

const KIND_STATUS: Record<DataKindResult["status"], { text: string; cls: string }> = {
  updated: { text: "更新済み", cls: "text-buy bg-buy/15" },
  not_updated: { text: "未更新", cls: "text-warn bg-warn/15" },
  failed: { text: "失敗", cls: "text-up bg-up/15" },
};

function ymd(d: string | null): string {
  return d ? d.replaceAll("-", "/") : "—";
}

/** 更新結果を「提供元 × データの種類」ごとに分けて表示する（リアルタイムと日次更新を混同しない） */
export function DataKindResults({ items }: { items: DataKindResult[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="mt-3 space-y-2" data-testid="data-kinds">
      {items.map((k) => (
        <li
          key={`${k.source}-${k.kind}`}
          data-testid="data-kind-result"
          data-kind={k.kind}
          data-status={k.status}
          className="rounded-xl border border-navy-600 bg-navy-900/40 px-3 py-2.5"
        >
          <div className="flex items-center gap-2">
            <span className="text-sm font-bold text-ink">{k.label}</span>
            <span className={`ml-auto rounded-full px-2.5 py-0.5 text-xs font-bold ${KIND_STATUS[k.status].cls}`}>
              {KIND_STATUS[k.status].text}
            </span>
          </div>
          <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
            <dt className="text-ink-muted">対象日</dt>
            <dd className="tabular-nums">{ymd(k.target_date)}</dd>
            <dt className="text-ink-muted">最終取得</dt>
            <dd className="tabular-nums">{dateTime(k.fetched_at)}</dd>
            <dt className="text-ink-muted">用途</dt>
            <dd>{k.usage}</dd>
          </dl>
          <p className={`mt-1 text-sm font-semibold ${k.realtime_judgement ? "text-buy" : "text-warn"}`}>
            取引中のリアルタイム判定：{k.realtime_judgement ? "可" : "不可"}
          </p>
          {k.status !== "updated" && <p className={`mt-1 text-sm ${KIND_STATUS[k.status].cls.split(" ")[0]}`}>{k.message}</p>}
          <p className="mt-0.5 text-xs text-ink-faint">{k.source_label}</p>
        </li>
      ))}
    </ul>
  );
}

/**
 * 「株価データ更新」ボタンと、最後の更新結果。
 * 押すとサーバーが全提供元から取得→検査→保存→指標の再計算→AI銘柄選定のやり直しを行う。
 * 現在値を取得するボタンではない。どの提供元のどの種類のデータを、どの対象日まで取得できたかを分けて表示する。
 */
export function RefreshPanel({ compact = false }: { compact?: boolean }) {
  const { toast, bump, refreshStatus, version } = useApp();
  const [info, setInfo] = useState<DataStatusResponse | null>(null);
  const [run, setRun] = useState<RefreshRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const polling = useRef(false);
  const mounted = useRef(true);

  const loadInfo = useCallback(async () => {
    try {
      const d = await api<DataStatusResponse>("/data/status");
      if (!mounted.current) return d;
      setInfo(d);
      if (d.last_run && !polling.current) setRun(d.last_run);
      return d;
    } catch (e) {
      if (mounted.current) setError(e instanceof ApiError ? e.message : "データの状態を読み込めません");
      return null;
    }
  }, []);

  const follow = useCallback(
    async (id: number) => {
      if (polling.current) return;
      polling.current = true;
      setBusy(true);
      setError(null);
      const started = Date.now();
      try {
        for (;;) {
          if (!mounted.current) return;
          if (Date.now() - started > CLIENT_TIMEOUT_MS) {
            setError("更新に時間がかかっています（タイムアウト）。しばらくしてから結果を確認してください");
            return;
          }
          let r: RefreshRun;
          try {
            r = await api<RefreshRun>(`/data/refresh/${id}`, { timeoutMs: 10000 });
          } catch (e) {
            // 一時的な通信エラーは待ち続ける（更新自体はサーバーで続いている）
            if (e instanceof ApiError && e.status === 404) throw e;
            r = { id, status: "running" } as RefreshRun;
          }
          if (!mounted.current) return;
          setElapsed(Math.floor((Date.now() - started) / 1000));
          if (r.status !== "running") {
            setRun(r);
            setBusy(false); // 終わったらすぐ押せるようにする（画面の読み直しは裏で行う）
            if (r.status === "done") toast(r.message);
            else toast(r.message || "株価データを更新できませんでした", "error");
            bump(); // 各画面を新しいデータで読み直す
            await Promise.all([refreshStatus(), loadInfo()]);
            return;
          }
          if (r.started_at) setRun(r);
          await new Promise((res) => setTimeout(res, POLL_MS));
        }
      } catch (e) {
        setError(e instanceof ApiError ? e.message : "更新の状態を確認できません");
      } finally {
        polling.current = false;
        if (mounted.current) setBusy(false);
      }
    },
    [bump, loadInfo, refreshStatus, toast],
  );

  useEffect(() => {
    mounted.current = true;
    void loadInfo().then((d) => {
      // 自動更新・別の画面からの更新が進行中なら、その終了を待つ
      if (d?.last_run?.status === "running") void follow(d.last_run.id);
    });
    return () => {
      mounted.current = false;
    };
  }, [loadInfo, follow, version]);

  async function start() {
    if (busy) return; // 二重実行の防止（サーバー側でもロックしている）
    setBusy(true);
    setError(null);
    try {
      const r = await post<{ run_id: number }>("/data/refresh");
      await follow(r.run_id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const id = (e.body as { run_id?: number } | null)?.run_id;
        if (id) {
          toast("ほかの更新が進行中です。終わるまでお待ちください");
          setBusy(false);
          await follow(id);
          return;
        }
      }
      if (e instanceof ApiError && e.status === 429) {
        const wait = (e.body as { wait_sec?: number } | null)?.wait_sec;
        setError(wait ? `${e.message}` : e.message);
      } else {
        setError(e instanceof ApiError ? e.message : "更新を開始できませんでした");
      }
      setBusy(false);
    }
  }

  const s = run?.summary ?? null;
  const kind = (info?.sources[0]?.kind ?? null) as StockState | null;
  const counts = info?.stocks ?? {};
  return (
    <Card testId="refresh-panel" className="text-sm">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs text-ink-muted">最終更新</p>
          <p className="text-base font-bold tabular-nums" data-testid="refresh-finished">
            {run?.finished_at ? dateTime(run.finished_at) : busy ? "更新中…" : "未更新"}
            {run && run.status !== "running" && (
              <span
                data-testid="refresh-result"
                data-status={run.status}
                className={`ml-2 ${run.status === "done" ? "text-buy" : "text-up"}`}
              >
                {RUN_TEXT[run.status]}
              </span>
            )}
          </p>
        </div>
        <Button onClick={start} disabled={busy} testId="refresh-button" className="shrink-0">
          {busy ? `更新中…${elapsed ? `（${elapsed}秒）` : ""}` : "株価データ更新"}
        </Button>
      </div>

      {error && (
        <p role="alert" data-testid="refresh-error" className="mt-2 rounded-lg bg-up/15 px-3 py-2 text-up">
          {error}
        </p>
      )}

      {info && (
        <p className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          {kind && <StateChip state={kind} testId="data-kind" />}
          {info.status.as_of && <span className="text-ink-muted">{dateTime(info.status.as_of)} 時点</span>}
        </p>
      )}

      {!compact && s?.data_kinds && run?.status !== "running" && <DataKindResults items={s.data_kinds} />}

      {!compact && s && run?.status !== "running" && (
        <details className="mt-3 rounded-xl bg-navy-900/60 px-3 py-2 text-ink-muted" data-testid="refresh-summary">
          <summary className="min-h-[36px] cursor-pointer py-1.5 font-semibold text-ink">
            更新結果の詳細（成功 <span data-testid="ok-count">{s.stocks.ok}</span>銘柄
            {s.stocks.failed + s.stocks.invalid + s.stocks.insufficient > 0 && (
              <span className="text-up">・問題 {s.stocks.failed + s.stocks.invalid + s.stocks.insufficient}銘柄</span>
            )}
            ）
          </summary>
          <div className="mt-2 space-y-2">
            <p>
              {run?.message}（成功 {s.stocks.ok}・失敗 {s.stocks.failed}・不整合 {s.stocks.invalid}・不足{" "}
              {s.stocks.insufficient}、{(s.duration_ms / 1000).toFixed(1)}秒）
            </p>
            {info && (
              <p data-testid="sources">
                提供元：
                {info.sources.map((x, i) => (
                  <span key={x.name}>
                    {i > 0 && "、"}
                    {x.label}（{STATE_TEXT[x.kind as StockState] ?? x.kind}）
                  </span>
                ))}
              </p>
            )}
            {Object.keys(counts).length > 0 && (
              <p data-testid="stock-counts">
                {Object.entries(counts)
                  .map(([k, v]) => `${STATE_TEXT[k as StockState] ?? k} ${v}`)
                  .join("・")}
                銘柄
              </p>
            )}
            {s.sources.map((x) => (
              <p key={x.name}>
                {x.label}：成功 {x.ok}・失敗 {x.failed}・不整合 {x.invalid}
                {x.aborted && <span className="text-up">（中断：{x.aborted}）</span>}
                {x.errors.length > 0 && <span className="text-up">　{x.errors.map((e) => `${e.message}（${e.count}件）`).join("／")}</span>}
              </p>
            ))}
            {s.screening && (
              <p>
                AI銘柄選定をやり直しました：{s.screening.scanned}銘柄を判定、候補 {s.screening.candidates}件
              </p>
            )}
            {s.warnings.length > 0 && (
              <ul className="space-y-0.5 text-warn">
                {s.warnings.map((w, i) => (
                  <li key={i}>・{w}</li>
                ))}
              </ul>
            )}
          </div>
        </details>
      )}
      {s?.screening_error && run?.status !== "running" && <p className="mt-2 text-up">{s.screening_error}</p>}
    </Card>
  );
}
