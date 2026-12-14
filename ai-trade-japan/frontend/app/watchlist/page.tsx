"use client";
import Link from "next/link";
import { StateChip } from "@/components/DataStatusBadge";
import { useState } from "react";
import { useApp } from "@/components/AppContext";
import { Button, Card, Empty, ErrorBox, Loading } from "@/components/ui";
import { ApiError, api, del, post } from "@/lib/api";
import { changeColor, dirColor, dirLabel, labelClass, num, pct } from "@/lib/format";
import type { StockHit, WatchItem } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function WatchlistPage() {
  const { version, toast } = useApp();
  const { data, error, loading, reload } = useApi<WatchItem[]>(`/watchlist?v=${version}`, 60000);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<StockHit[]>([]);
  const [searching, setSearching] = useState(false);

  async function search() {
    if (!q.trim()) return;
    setSearching(true);
    try {
      setHits(await api<StockHit[]>(`/stocks?q=${encodeURIComponent(q.trim())}`));
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "検索できませんでした", "error");
    } finally {
      setSearching(false);
    }
  }

  async function add(code: string) {
    try {
      await post("/watchlist", { code });
      toast("追加しました");
      setHits([]);
      setQ("");
      await reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "追加できませんでした", "error");
    }
  }

  async function remove(item: WatchItem) {
    if (!window.confirm(`${item.name}（${item.code}）をウォッチリストから外しますか？`)) return;
    try {
      await del(`/watchlist/${item.code}`);
      toast("外しました");
      await reload();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "外せませんでした", "error");
    }
  }

  return (
    <div data-testid="page-watchlist">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="銘柄名またはコードで検索"
          aria-label="銘柄検索"
          data-testid="watch-search"
          className="min-h-[48px] flex-1 rounded-2xl border border-white/10 bg-black/30 px-3"
        />
        <Button type="submit" disabled={searching || !q.trim()} testId="watch-search-go">
          検索
        </Button>
      </form>
      {hits.length > 0 && (
        <Card className="mt-2 p-2">
          <ul>
            {hits.map((h) => (
              <li key={h.code} className="flex items-center justify-between gap-2 border-b border-white/[0.08] py-2 last:border-0">
                <span className="min-w-0 truncate text-sm">
                  {h.name} <span className="text-xs text-ink-muted">{h.code}・{h.market}</span>
                </span>
                <Button variant="ghost" onClick={() => add(h.code)} testId={`watch-add-${h.code}`} className="shrink-0">
                  追加
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <div className="mt-4">
        {error && <ErrorBox message={error} onRetry={reload} />}
        {loading && !data && <Loading />}
        {data && data.length === 0 && <Empty>ウォッチリストは空です。上の検索から追加してください。</Empty>}
        {data && data.length > 0 && (
          <ul className="space-y-2" data-testid="watch-list">
            {data.map((w) => (
              <li key={w.code} data-testid="watch-item" data-code={w.code} className="flex items-center gap-2 rounded-2xl border border-white/[0.07] bg-white/[0.03] p-3">
                <Link href={`/analysis/${w.code}`} className="min-w-0 flex-1">
                  <p className="truncate font-bold">
                    {w.name} <span className="text-xs font-normal text-ink-muted">{w.code}</span>
                  </p>
                  {w.price !== null ? (
                    <p className="flex items-center gap-2 text-sm tabular-nums">
                      {num(w.price)}円 <span className={changeColor(w.change_pct)}>{pct(w.change_pct)}</span>
                      {w.data_state && w.data_state !== "realtime" && <StateChip state={w.data_state} />}
                    </p>
                  ) : (
                    <p className="text-sm text-ink-muted">
                      価格を表示できません {w.data_state && <StateChip state={w.data_state} />}
                    </p>
                  )}
                  {w.label && w.direction && (
                    <p className="mt-1 flex items-center gap-2 text-xs">
                      <span className={`rounded border px-1.5 py-0.5 font-bold ${labelClass(w.label)}`}>{w.label}</span>
                      <span className={dirColor(w.direction)}>{dirLabel(w.direction)}</span>
                      <span className="text-ink-muted">AIスコア {w.score}</span>
                    </p>
                  )}
                  {w.error && <p className="text-xs text-up">{w.error}</p>}
                </Link>
                <button type="button" onClick={() => remove(w)} data-testid="watch-remove" className="min-h-[44px] shrink-0 rounded-lg px-3 text-xs text-ink-muted active:bg-white/[0.06]">
                  外す
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
