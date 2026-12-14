import { describe, expect, it } from "vitest";
import { changeColor, compact, dirColor, dirLabel, modeLabel, num, pct, signedYen, time, yen } from "@/lib/format";

describe("format", () => {
  it("num: 桁区切りと欠損値", () => {
    expect(num(4451)).toBe("4,451");
    expect(num(4451.5)).toBe("4,451.5");
    expect(num(18, 1)).toBe("18.0");
    expect(num(null)).toBe("—");
    expect(num(Number.NaN)).toBe("—");
  });
  it("yen / signedYen", () => {
    expect(yen(890200)).toBe("890,200円");
    expect(yen(undefined)).toBe("—");
    expect(signedYen(6400)).toBe("+6,400円");
    expect(signedYen(-3800)).toBe("-3,800円");
    expect(signedYen(0)).toBe("0円");
  });
  it("pct は符号付き", () => {
    expect(pct(0.11)).toBe("+0.11%");
    expect(pct(-1.234)).toBe("-1.23%");
    expect(pct(null)).toBe("—");
  });
  it("compact は億・万", () => {
    expect(compact(250_000_000)).toBe("2.5億");
    expect(compact(12_000)).toBe("1.2万");
    expect(compact(999)).toBe("999");
  });
  it("time は日本時間で表示", () => {
    expect(time("2026-12-08T01:45:00Z")).toBe("10:45");
    expect(time("2026-12-08T10:45:00+09:00")).toBe("10:45");
    expect(time("bad")).toBe("—");
    expect(time(null)).toBe("—");
  });
  it("色：上昇=赤・下落=青、買い=緑・売り=オレンジ", () => {
    expect(changeColor(1)).toBe("text-up");
    expect(changeColor(-1)).toBe("text-down");
    expect(changeColor(0)).toBe("text-ink-muted");
    expect(dirColor("buy")).toBe("text-buy");
    expect(dirColor("sell")).toBe("text-sell");
    expect(dirLabel("buy")).toBe("買い");
    expect(modeLabel("cautious")).toBe("慎重");
    expect(modeLabel("aggressive")).toBe("積極");
  });
});

describe("データの種類の表示", () => {
  it("日次更新の分足をリアルタイムと表示しない", async () => {
    const { STATE_TEXT } = await import("@/lib/format");
    expect(STATE_TEXT.eod_minute).toBe("日次更新の分足データ");
    expect(STATE_TEXT.eod_minute).not.toContain("リアルタイム");
    expect(STATE_TEXT.delayed).toBe("遅延データ");
    expect(STATE_TEXT.daily).toBe("日足データ");
    expect(STATE_TEXT.sample).toBe("サンプルデータ");
    expect(STATE_TEXT.error).toBe("データ取得エラー");
  });
});
