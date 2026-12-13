"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, ErrorBox, Loading, Section } from "@/components/ui";
import { ApiError, api, getToken, post, put, setToken } from "@/lib/api";
import type { DataStatusResponse, Health, NotifySettings, Settings } from "@/lib/types";
import { useApi } from "@/lib/useApi";

type NumKey = Exclude<keyof Settings, "mode" | "notify" | "refresh_interval_sec" | "delayed_policy" | "source_priority">;

const FIELDS: { key: NumKey; label: string; step: string; hint?: string }[] = [
  { key: "capital", label: "資金（円）", step: "10000" },
  { key: "max_loss_per_trade_pct", label: "1回の最大損失（資金の%）", step: "0.1" },
  { key: "daily_max_loss_pct", label: "1日の最大損失（資金の%）", step: "0.1" },
  { key: "max_positions", label: "最大同時保有数", step: "1" },
  { key: "max_consecutive_losses", label: "連敗で停止する回数", step: "1" },
  { key: "min_rr", label: "必要なリスクリワード（1:x）", step: "0.1" },
  { key: "fee_per_order_yen", label: "手数料（片道・定額円）", step: "1" },
  { key: "fee_rate_pct", label: "手数料（片道・約定代金の%）", step: "0.001" },
  { key: "slippage_ticks", label: "スリッページ（片道・呼値の数）", step: "1" },
  { key: "min_avg_turnover_yen", label: "流動性の下限（20日平均売買代金・円）", step: "10000000" },
  { key: "max_spread_ticks", label: "許容スプレッド（呼値の数）", step: "1" },
  { key: "cautious_strong", label: "慎重：強い候補の点数", step: "1" },
  { key: "cautious_candidate", label: "慎重：候補の点数", step: "1" },
  { key: "aggressive_strong", label: "積極：強い候補の点数", step: "1" },
  { key: "aggressive_candidate", label: "積極：候補の点数", step: "1" },
  { key: "min_volume_ratio_cautious", label: "慎重：必要な出来高倍率", step: "0.1" },
  { key: "volume_surge_ratio", label: "出来高急増とみなす倍率", step: "0.5" },
  { key: "spike_pct", label: "急騰・急落とみなす5分間の変化（%）", step: "0.5" },
  { key: "crosscheck_tolerance_pct", label: "提供元の照合で警告する価格差（%）", step: "0.1" },
];

const NOTIFY: { key: keyof NotifySettings; label: string }[] = [
  { key: "new_candidate", label: "新しい買い・売り候補" },
  { key: "entry_ready", label: "エントリー条件の成立" },
  { key: "take_profit", label: "利確価格への到達" },
  { key: "stop_loss", label: "損切価格への到達" },
  { key: "volume_surge", label: "出来高急増" },
  { key: "price_spike", label: "急騰・急落" },
  { key: "signal_invalidated", label: "シグナルの無効化" },
];

function b64ToBuffer(b64: string): ArrayBuffer {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const buf = new ArrayBuffer(raw.length);
  const view = new Uint8Array(buf);
  for (let i = 0; i < raw.length; i++) view[i] = raw.charCodeAt(i);
  return buf;
}

export default function SettingsPage() {
  const { toast, refreshStatus } = useApp();
  const { data, error, reload } = useApi<Settings>("/settings");
  const health = useApi<Health>("/health");
  const ds = useApi<DataStatusResponse>("/data/status");
  const [interval, setIntervalSec] = useState<Settings["refresh_interval_sec"]>(0);
  const [delayedPolicy, setDelayedPolicy] = useState<Settings["delayed_policy"]>("reference");
  const [priority, setPriority] = useState<string[]>([]);
  const [form, setForm] = useState<Record<string, string>>({});
  const [notify, setNotify] = useState<NotifySettings | null>(null);
  const [token, setTok] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!data) return;
    setForm(Object.fromEntries(FIELDS.map((f) => [f.key, String(data[f.key])])));
    setNotify(data.notify);
    setIntervalSec(data.refresh_interval_sec);
    setDelayedPolicy(data.delayed_policy);
  }, [data]);

  useEffect(() => {
    if (ds.data) setPriority(ds.data.priority);
  }, [ds.data]);

  function move(i: number, d: -1 | 1) {
    setPriority((p) => {
      const q = [...p];
      const j = i + d;
      if (j < 0 || j >= q.length) return p;
      const a = q[i];
      const b = q[j];
      if (a === undefined || b === undefined) return p;
      q[i] = b;
      q[j] = a;
      return q;
    });
  }

  useEffect(() => setTok(getToken()), []);

  async function save() {
    const patch: Record<string, unknown> = {};
    for (const f of FIELDS) {
      const v = Number(form[f.key]);
      if (!Number.isFinite(v)) return toast(`${f.label} を数値で入力してください`, "error");
      patch[f.key] = v;
    }
    patch.notify = notify;
    patch.refresh_interval_sec = interval;
    patch.delayed_policy = delayedPolicy;
    if (ds.data && ds.data.sources.length > 1) patch.source_priority = priority;
    setSaving(true);
    try {
      await put<Settings>("/settings", patch);
      toast("設定を保存しました");
      await reload();
      await refreshStatus();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "保存できませんでした", "error");
    } finally {
      setSaving(false);
    }
  }

  async function enablePush() {
    try {
      const key = await api<{ enabled: boolean; public_key: string | null }>("/push/public-key");
      if (!key.enabled || !key.public_key) return toast("サーバーに Web Push の鍵が設定されていません", "error");
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
        return toast("この端末・ブラウザはプッシュ通知に対応していません（iPhone はホーム画面に追加してから）", "error");
      }
      const perm = await Notification.requestPermission();
      if (perm !== "granted") return toast("通知が許可されませんでした", "error");
      const reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBuffer(key.public_key) });
      const json = sub.toJSON();
      await post("/push/subscribe", { endpoint: json.endpoint, keys: json.keys });
      toast("プッシュ通知を有効にしました");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "プッシュ通知を有効にできませんでした", "error");
    }
  }

  async function disablePush() {
    try {
      if (!("serviceWorker" in navigator)) return toast("この端末・ブラウザはプッシュ通知に対応していません", "error");
      const reg = await navigator.serviceWorker.getRegistration();
      const sub = await reg?.pushManager.getSubscription();
      if (!sub) return toast("この端末ではプッシュ通知は有効になっていません");
      await post("/push/unsubscribe", { endpoint: sub.endpoint });
      await sub.unsubscribe();
      toast("この端末のプッシュ通知を解除しました");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "プッシュ通知を解除できませんでした", "error");
    }
  }

  async function testPush() {
    try {
      const r = await post<{ sent: number }>("/push/test");
      toast(r.sent ? "テスト通知を送りました" : "送信先の端末が登録されていません");
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "送信できませんでした", "error");
    }
  }

  return (
    <div data-testid="page-settings">
      <h1 className="text-lg font-extrabold">設定</h1>
      <div className="mt-3 grid grid-cols-2 gap-3">
        <Link href="/backtest" data-testid="link-backtest" className="grid min-h-[56px] place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.04] text-sm font-bold">
          バックテスト
        </Link>
        <Link href="/notifications" className="grid min-h-[56px] place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.04] text-sm font-bold">
          通知一覧
        </Link>
        <Link href="/research" data-testid="link-research" className="col-span-2 grid min-h-[56px] place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.04] text-sm font-bold">
          研究（予測モデルの検証・承認）
        </Link>
        <Link href="/free-data" data-testid="link-free-data" className="col-span-2 grid min-h-[56px] place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.04] text-sm font-bold">
          無料データの取得（キーの登録）
        </Link>
        <Link href="/import" data-testid="link-import" className="col-span-2 grid min-h-[56px] place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.04] text-sm font-bold">
          API を使わない株価の取得（CSV・RSS 中継）
        </Link>
      </div>

      {health.data && (
        <Card className="mt-3 text-xs text-ink-muted" testId="health">
          <p>
            株価データ：
            {health.data.sample ? "サンプル（実際の株価ではありません）" : (health.data.sources ?? [health.data.provider]).join("、")}
          </p>
          <p>AI の解説（LLM）：{health.data.llm ? "利用可能" : "未設定（定型文で表示）"}</p>
          <p>プッシュ通知：{health.data.push ? "サーバー設定済み" : "未設定（アプリ内の通知一覧のみ）"}</p>
          <p>合言葉：{health.data.auth_required ? "必要" : "不要（サーバーで未設定）"}</p>
        </Card>
      )}

      <Section title="合言葉（アクセス用トークン）">
        <Card>
          <p className="mb-2 text-xs text-ink-muted">サーバーに APP_ACCESS_TOKEN を設定した場合に入力します。この端末にだけ保存されます。</p>
          <div className="flex gap-2">
            <input
              type="password"
              value={token}
              onChange={(e) => setTok(e.target.value)}
              aria-label="合言葉"
              data-testid="token-input"
              autoComplete="off"
              className="min-h-[48px] flex-1 rounded-2xl border border-white/10 bg-black/30 px-3"
            />
            <Button
              variant="ghost"
              testId="token-save"
              onClick={() => {
                setToken(token.trim());
                toast(token.trim() ? "合言葉を保存しました" : "合言葉を消去しました");
              }}
            >
              保存
            </Button>
          </div>
        </Card>
      </Section>

      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && notify && (
        <>
          <Section title="株価データ" testId="data-settings">
            <Card>
              <p className="text-xs text-ink-muted">自動更新（取引時間中のみ）</p>
              <div className="mt-2 grid grid-cols-2 gap-2" role="radiogroup" aria-label="自動更新の間隔">
                {(ds.data?.refresh.options ?? [{ value: 0, label: "手動", allowed: true, reason: null }]).map((o) => (
                  <label
                    key={o.value}
                    title={o.reason ?? undefined}
                    className={`flex min-h-[44px] items-center gap-2 rounded-xl border px-3 text-sm ${
                      interval === o.value ? "border-gold text-gold" : "border-white/15"
                    } ${o.allowed ? "" : "opacity-40"}`}
                  >
                    <input
                      type="radio"
                      name="refresh-interval"
                      value={o.value}
                      checked={interval === o.value}
                      disabled={!o.allowed}
                      onChange={() => setIntervalSec(o.value as Settings["refresh_interval_sec"])}
                      data-testid={`refresh-interval-${o.value}`}
                    />
                    {o.label}
                  </label>
                ))}
              </div>
              {ds.data?.refresh.options.some((o) => !o.allowed) && (
                <p className="mt-2 text-xs text-warn">{ds.data.refresh.options.find((o) => !o.allowed)?.reason}</p>
              )}

              <label className="mt-4 block text-xs text-ink-muted">
                遅延データのときの候補
                <select
                  value={delayedPolicy}
                  onChange={(e) => setDelayedPolicy(e.target.value as Settings["delayed_policy"])}
                  data-testid="delayed-policy"
                  className="mt-1 min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 text-ink"
                >
                  <option value="reference">参考として表示する（「遅延データ・参考」と明示）</option>
                  <option value="exclude">候補を出さない</option>
                </select>
              </label>

              {ds.data && (
                <div className="mt-4 text-xs text-ink-muted" data-testid="source-priority">
                  <p>データ提供元（上ほど優先。価格は平均せず、優先の高い提供元を採用）</p>
                  <ol className="mt-2 space-y-1">
                    {priority.map((name, i) => {
                      const src = ds.data?.sources.find((x) => x.name === name);
                      return (
                        <li key={name} className="flex min-h-[44px] items-center justify-between rounded-xl border border-white/15 px-3">
                          <span>
                            {i + 1}. {src?.label ?? name}
                            {src && <span className="ml-1 text-ink-faint">（{src.capabilities.notes}）</span>}
                          </span>
                          {priority.length > 1 && (
                            <span className="flex gap-1">
                              <button type="button" aria-label="上へ" onClick={() => move(i, -1)} className="h-9 w-9 rounded-lg bg-white/10">↑</button>
                              <button type="button" aria-label="下へ" onClick={() => move(i, 1)} className="h-9 w-9 rounded-lg bg-white/10">↓</button>
                            </span>
                          )}
                        </li>
                      );
                    })}
                  </ol>
                </div>
              )}
            </Card>
          </Section>

          <Section title="資金管理・判定">
            <Card>
              <div className="grid grid-cols-1 gap-3">
                {FIELDS.map((f) => (
                  <label key={f.key} className="text-xs text-ink-muted">
                    {f.label}
                    <input
                      type="number"
                      inputMode="decimal"
                      step={f.step}
                      value={form[f.key] ?? ""}
                      onChange={(e) => setForm((s) => ({ ...s, [f.key]: e.target.value }))}
                      data-testid={`setting-${f.key}`}
                      className="mt-1 min-h-[48px] w-full rounded-2xl border border-white/10 bg-black/30 px-3 tabular-nums text-ink"
                    />
                  </label>
                ))}
              </div>
            </Card>
          </Section>
          <Section title="通知する出来事">
            <Card>
              <ul className="space-y-1">
                {NOTIFY.map((n) => (
                  <li key={n.key}>
                    <label className="flex min-h-[44px] items-center justify-between text-sm">
                      {n.label}
                      <input
                        type="checkbox"
                        checked={notify[n.key]}
                        onChange={(e) => setNotify({ ...notify, [n.key]: e.target.checked })}
                        data-testid={`notify-${n.key}`}
                        className="h-5 w-5 accent-[#d6b25e]"
                      />
                    </label>
                  </li>
                ))}
              </ul>
              <div className="mt-3 grid grid-cols-2 gap-2">
                <Button variant="ghost" onClick={enablePush} testId="push-enable">プッシュ通知を有効化</Button>
                <Button variant="ghost" onClick={testPush} testId="push-test">テスト送信</Button>
                <Button variant="ghost" onClick={disablePush} testId="push-disable" className="col-span-2">この端末の通知を解除</Button>
              </div>
            </Card>
          </Section>
          <div className="sticky bottom-[calc(72px+env(safe-area-inset-bottom))] mt-4">
            <Button onClick={save} disabled={saving} className="w-full shadow-xl" testId="settings-save">
              {saving ? "保存中…" : "設定を保存"}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
