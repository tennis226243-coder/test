import { describe, expect, it } from "vitest";
import { isStockCode, parsePositive, validExplanation } from "@/lib/validate";

const ok = { source: "llm", as_of: "2026-12-08T10:45:00+09:00", summary: "要約", points: ["根拠1"], risks: [], note: "" };

describe("validExplanation", () => {
  it("正しい形を受け入れる", () => {
    expect(validExplanation(ok)).toBe(true);
    expect(validExplanation({ ...ok, source: "template", risks: ["注意"] })).toBe(true);
  });
  it("不正な形を拒否する", () => {
    expect(validExplanation(null)).toBe(false);
    expect(validExplanation("text")).toBe(false);
    expect(validExplanation({ ...ok, source: "other" })).toBe(false);
    expect(validExplanation({ ...ok, summary: "" })).toBe(false);
    expect(validExplanation({ ...ok, summary: "あ".repeat(401) })).toBe(false);
    expect(validExplanation({ ...ok, points: [] })).toBe(false);
    expect(validExplanation({ ...ok, points: ["a", "b", "c", "d", "e", "f"] })).toBe(false);
    expect(validExplanation({ ...ok, points: [1] })).toBe(false);
    expect(validExplanation({ ...ok, risks: "x" })).toBe(false);
    expect(validExplanation({ ...ok, note: undefined })).toBe(false);
  });
});

describe("isStockCode / parsePositive", () => {
  it("銘柄コード", () => {
    expect(isStockCode("7203")).toBe(true);
    expect(isStockCode("130A")).toBe(true);
    expect(isStockCode("720")).toBe(false);
    expect(isStockCode("abcd")).toBe(false);
    expect(isStockCode("72031")).toBe(false);
  });
  it("正の数", () => {
    expect(parsePositive("1,000")).toBe(1000);
    expect(parsePositive("0")).toBeNull();
    expect(parsePositive("-5")).toBeNull();
    expect(parsePositive("abc")).toBeNull();
  });
});
