"use client";
import { useState } from "react";
import { useApp } from "@/components/AppContext";
import { CandidateCard } from "@/components/CandidateCard";
import { DataNotice } from "@/components/DataStatusBadge";
import { ModeSwitch } from "@/components/ModeSwitch";
import { RefreshPanel } from "@/components/RefreshPanel";
import { Button, Card, Empty, ErrorBox, Loading, Section } from "@/components/ui";
import { post, ApiError } from "@/lib/api";
import { modeLabel, time } from "@/lib/format";
import type { Screening } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const CONDITIONS = [
  "出来高急増", "売買代金上位", "値上がり率・値下がり率", "VWAP上抜け・下抜け", "高値・安値更新",
  "ゴールデンクロス・デッドクロス", "RSIの変化", "MACDの変化", "ブレイクアウト", "押し目買い", "戻り売り",
];

export default function ScreeningPage() {
  const { version, toast, refreshStatus } = useApp();
  const { data, error, reload } = useApi<Screening>(`/screening?v=${version}`, 60000);
  const [scanning, setScanning] = useState(false);

  async function scan() {
    setScanning(true);
    try {
      const r = await post<{ created: unknown[]; error: string | null }>("/scan");
      if (r.error) toast(r.error, "error");
      else toast(r.created.length ? `新しい通知 ${r.created.length} 件` : "走査しました（新しい通知はありません）");
      await Promise.all([reload(), refreshStatus()]);
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "走査に失敗しました", "error");
    } finally {
      setScanning(false);
    }
  }

  return (
    <div data-testid="page-screening">
      <ModeSwitch />
      <div className="mt-3">
        <RefreshPanel compact />
      </div>
      <div className="mt-3">
        <DataNotice status={data?.status ?? null} />
      </div>
      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data && !error && <Loading text="全銘柄を判定しています…" />}
      {data && (
        <>
          <Card className="text-xs text-ink-muted">
            <div className="flex items-center justify-between gap-3">
              <p>
                {modeLabel(data.mode)}モード：{data.thresholds.strong}点以上「強い候補」、{data.thresholds.candidate}点以上「候補」。
                判定時刻 {time(data.as_of)}
              </p>
              <Button variant="ghost" onClick={scan} disabled={scanning} testId="scan" className="shrink-0">
                {scanning ? "走査中…" : "今すぐ走査"}
              </Button>
            </div>
            <p className="mt-2">
              {data.scanned} 銘柄を判定
              {Object.entries(data.excluded).map(([k, v]) => `・${k} ${v}件を除外`).join("")}
            </p>
            {!data.risk.allow_new && <p className="mt-2 text-up">新規エントリー停止中：{data.risk.reasons.join("／")}</p>}
          </Card>

          <Section title={`ランキング（最大10件）`} testId="ranking">
            {data.candidates.length === 0 ? (
              <Empty>
                <span data-testid="no-candidates">条件を満たす銘柄はありません。無理にエントリーせず様子を見ましょう。</span>
              </Empty>
            ) : (
              <div className="space-y-3">
                {data.candidates.map((c) => (
                  <CandidateCard key={`${c.code}-${c.direction}`} c={c} />
                ))}
              </div>
            )}
          </Section>

          {data.watch.length > 0 && (
            <Section title="様子見（点数上位）">
              <div className="space-y-3">
                {data.watch.map((c) => (
                  <CandidateCard key={`w-${c.code}`} c={c} showPlan={false} />
                ))}
              </div>
            </Section>
          )}

          <Section title="スクリーニング条件">
            <Card className="text-xs text-ink-muted">
              <div className="flex flex-wrap gap-1.5">
                {CONDITIONS.map((c) => (
                  <span key={c} className="rounded-full border border-white/15 px-2 py-1">{c}</span>
                ))}
              </div>
              <p className="mt-2">流動性が低い銘柄・データが不足している銘柄は除外します。売り候補は貸借銘柄（空売り可）のみです。</p>
            </Card>
          </Section>
        </>
      )}
    </div>
  );
}
