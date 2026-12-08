"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useApp } from "@/components/AppContext";
import { CandidateCard } from "@/components/CandidateCard";
import { DataNotice } from "@/components/DataStatusBadge";
import { Button, Empty, ErrorBox, Loading, Section } from "@/components/ui";
import { isStockCode } from "@/lib/validate";
import type { Screening } from "@/lib/types";
import { useApi } from "@/lib/useApi";

export default function AnalysisListPage() {
  const { version } = useApp();
  const router = useRouter();
  const { data, error, reload } = useApi<Screening>(`/screening?v=${version}`, 60000);
  const [code, setCode] = useState("");
  const buys = data?.candidates.filter((c) => c.direction === "buy") ?? [];
  const sells = data?.candidates.filter((c) => c.direction === "sell") ?? [];

  return (
    <div data-testid="page-analysis">
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (isStockCode(code.trim())) router.push(`/analysis/${code.trim()}`);
        }}
      >
        <input
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          inputMode="numeric"
          maxLength={4}
          placeholder="銘柄コード（例 7203）"
          aria-label="銘柄コード"
          data-testid="code-input"
          className="min-h-[48px] flex-1 rounded-xl border border-navy-500 bg-navy-900 px-3"
        />
        <Button type="submit" disabled={!isStockCode(code.trim())} testId="code-go">
          分析
        </Button>
      </form>
      <div className="mt-3">
        <DataNotice status={data?.status ?? null} />
      </div>
      {error && <ErrorBox message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && (
        <>
          <Section title={`買い候補（${buys.length}）`} testId="buy-list">
            {buys.length === 0 ? <Empty>買い候補はありません</Empty> : (
              <div className="space-y-3">{buys.map((c) => <CandidateCard key={c.code} c={c} />)}</div>
            )}
          </Section>
          <Section title={`売り候補（${sells.length}）`} testId="sell-list">
            {sells.length === 0 ? <Empty>売り候補はありません（売りは貸借銘柄のみ）</Empty> : (
              <div className="space-y-3">{sells.map((c) => <CandidateCard key={c.code} c={c} />)}</div>
            )}
          </Section>
        </>
      )}
    </div>
  );
}
