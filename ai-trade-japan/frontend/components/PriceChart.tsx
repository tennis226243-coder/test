"use client";
import { useEffect, useRef, useState } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useApi } from "@/lib/useApi";
import type { BarsResponse, Plan, Timeframe } from "@/lib/types";
import { ErrorBox } from "./ui";

const TFS: { tf: Timeframe; label: string }[] = [
  { tf: "1m", label: "1分" },
  { tf: "3m", label: "3分" },
  { tf: "5m", label: "5分" },
  { tf: "15m", label: "15分" },
  { tf: "30m", label: "30分" },
  { tf: "1d", label: "日足" },
];

const LINES = [
  { key: "sma5", color: "#d6b25e", title: "SMA5" },
  { key: "sma25", color: "#a78bfa", title: "SMA25" },
  { key: "sma75", color: "#5eead4", title: "SMA75" },
  { key: "vwap", color: "#f472b6", title: "VWAP" },
] as const;

export function PriceChart({ code, plan, initialTf = "5m" }: { code: string; plan?: Plan | null; initialTf?: Timeframe }) {
  const [tf, setTf] = useState<Timeframe>(initialTf);
  const { data, error, reload } = useApi<BarsResponse>(`/stocks/${code}/bars?tf=${tf}`, 60000);
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<IChartApi | null>(null);
  const series = useRef<{ candle?: ISeriesApi<"Candlestick">; volume?: ISeriesApi<"Histogram">; lines: Record<string, ISeriesApi<"Line">> }>({ lines: {} });

  useEffect(() => {
    if (!box.current) return;
    const c = createChart(box.current, {
      height: 300,
      layout: { background: { type: ColorType.Solid, color: "#080d1a" }, textColor: "#8b9ab5", fontSize: 11 },
      grid: { vertLines: { color: "#111c33" }, horzLines: { color: "#111c33" } },
      rightPriceScale: { borderColor: "#1a2846" },
      timeScale: { borderColor: "#1a2846", timeVisible: true, secondsVisible: false },
      crosshair: { mode: CrosshairMode.Normal },
      autoSize: true,
    });
    // 値上がり＝赤、値下がり＝青
    const candle = c.addCandlestickSeries({
      upColor: "#ff4d5e",
      downColor: "#3d8bff",
      borderUpColor: "#ff4d5e",
      borderDownColor: "#3d8bff",
      wickUpColor: "#ff4d5e",
      wickDownColor: "#3d8bff",
    });
    const volume = c.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, color: "#24365c" });
    c.priceScale("vol").applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    const lines: Record<string, ISeriesApi<"Line">> = {};
    for (const l of LINES) {
      lines[l.key] = c.addLineSeries({ color: l.color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title: l.title });
    }
    chart.current = c;
    series.current = { candle, volume, lines };
    return () => {
      c.remove();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const s = series.current;
    if (!data || !s.candle || !s.volume) return;
    s.candle.setData(data.bars.map((b) => ({ time: b.time as UTCTimestamp, open: b.open, high: b.high, low: b.low, close: b.close })));
    s.volume.setData(
      data.bars.map((b) => ({ time: b.time as UTCTimestamp, value: b.volume, color: b.close >= b.open ? "#ff4d5e55" : "#3d8bff55" })),
    );
    for (const l of LINES) {
      const pts = data.overlays[l.key] ?? [];
      s.lines[l.key]?.setData(pts.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    }
    // エントリー・利確・損切の線
    const created = [] as ReturnType<ISeriesApi<"Candlestick">["createPriceLine"]>[];
    if (plan) {
      created.push(
        s.candle.createPriceLine({ price: plan.take_profit, color: "#22c55e", lineStyle: LineStyle.Dashed, lineWidth: 1, title: "利確", axisLabelVisible: true }),
        s.candle.createPriceLine({ price: plan.stop_loss, color: "#ff8a3d", lineStyle: LineStyle.Dashed, lineWidth: 1, title: "損切", axisLabelVisible: true }),
        s.candle.createPriceLine({ price: plan.entry, color: "#d6b25e", lineStyle: LineStyle.Dotted, lineWidth: 1, title: "エントリー", axisLabelVisible: true }),
      );
    }
    chart.current?.timeScale().fitContent();
    return () => {
      for (const p of created) s.candle?.removePriceLine(p);
    };
  }, [data, plan]);

  return (
    <div data-testid="price-chart">
      <div role="tablist" aria-label="時間足" className="mb-2 flex gap-1 overflow-x-auto">
        {TFS.map((t) => (
          <button
            key={t.tf}
            type="button"
            role="tab"
            aria-selected={tf === t.tf}
            data-testid={`tf-${t.tf}`}
            onClick={() => setTf(t.tf)}
            className={`min-h-[40px] min-w-[52px] rounded-lg px-2 text-xs font-bold ${tf === t.tf ? "bg-gold text-abyss" : "bg-white/[0.06] text-ink-muted"}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {error && <ErrorBox message={error} onRetry={reload} />}
      <div ref={box} className="h-[300px] w-full overflow-hidden rounded-xl border border-white/[0.08]" data-bars={data?.bars.length ?? 0} />
      {data && data.data?.kind === "eod_minute" && data.target_date && tf !== "1d" && (
        <p data-testid="chart-target" className="mt-2 text-xs text-warn">
          日次更新の分足（対象日 {data.target_date.replaceAll("-", "/")}）です。リアルタイムではなく、現在の価格ではありません。
        </p>
      )}
      {data && data.bars.some((b) => (b.missing ?? 0) > 0) && (
        <p data-testid="chart-gaps" className="mt-1 text-xs text-ink-muted">
          1分足が欠けている足が {data.bars.filter((b) => (b.missing ?? 0) > 0).length}本あります（補っていません。AI判定では通常の足として扱いません）
        </p>
      )}
      {data && data.bars.length === 0 && (
        <p data-testid="no-bars" className="mt-2 text-xs text-ink-muted">
          この時間足のデータはありません（データ提供元が提供していない時間足は作り出しません）
        </p>
      )}
      <div className="mt-1 flex flex-wrap gap-3 text-xs text-ink-muted">
        {LINES.map((l) => (
          <span key={l.key} className="flex items-center gap-1">
            <span className="inline-block h-0.5 w-3" style={{ background: l.color }} />
            {l.title}
          </span>
        ))}
      </div>
    </div>
  );
}
