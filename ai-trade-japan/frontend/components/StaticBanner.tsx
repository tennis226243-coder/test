"use client";
import { useEffect, useState } from "react";
import { api, STATIC_MODE } from "@/lib/api";
import { dateTime } from "@/lib/format";

interface Meta {
  generated_at: string;
  sources: string[];
  sample: boolean;
}

/** 閲覧専用版（GitHub Pages）であることと、分析結果を作った時刻を常に表示する。 */
export function StaticBanner() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!STATIC_MODE) return;
    api<Meta>("/meta").then(setMeta, () => setError(true));
  }, []);
  if (!STATIC_MODE) return null;
  return (
    <div className="mx-auto max-w-xl px-4 pt-2" data-testid="static-banner">
      <p className="rounded-2xl border border-warn/40 bg-warn/10 px-3 py-2 text-xs leading-relaxed text-warn">
        閲覧専用版：{meta ? `${dateTime(meta.generated_at)} 時点` : error ? "作成時刻が不明" : "読み込み中"}の分析結果です（自動更新・リアルタイムではありません）。
        {meta?.sample && "サンプルデータ（実際の株価ではありません）です。"}
        取引の記録・設定の変更・データ更新はできません。
      </p>
    </div>
  );
}
