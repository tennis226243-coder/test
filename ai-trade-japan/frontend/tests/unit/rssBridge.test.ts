import { describe, expect, it } from "vitest";
import { manifestXml, originOf } from "@/lib/excelManifest";
import {
  Changes, asDate, asTime, barTimeHint, collect, normCode, parseBars, parseQuotes, todayJst, validateConfigs,
} from "@/lib/rssBridge";

describe("rssBridge：Excel の値の読み取り", () => {
  it("銘柄コード・日付・時刻の形式", () => {
    expect(normCode(7203)).toBe("7203");
    expect(normCode("7203.T")).toBe("7203");
    expect(normCode("130a")).toBe("130A");
    expect(normCode("N225")).toBe("N225");
    expect(normCode("2026/12/08")).toBeNull();
    expect(asDate(46364)).toBe("2026-12-08"); // Excel のシリアル値
    expect(asDate(46364, "2026/12/08")).toBe("2026-12-08");
    expect(asDate("2026/02/30")).toBeNull();
    expect(asTime(9 / 24)).toBe("09:00:00");
    expect(asTime(0.37572916666666667)).toBe("09:01:03");
    expect(asTime(0, "9:01")).toBe("09:01:00");
    expect(asTime(46364.375, "2026/12/08 9:00")).toBe("09:00:00");
  });

  it("銘柄ごとのブロック・約定なしの行・開始/終了時刻", () => {
    const rows = [
      ["銘柄コード", 7203, "トヨタ自動車"],
      [null, null, null],
      ["日付", "時刻", "始値", "高値", "安値", "終値", "出来高"],
      [46364, 0.375, 2800, 2810, 2795, 2805, 12000],
      [46364, 0.3756944444, "2,805", 2806, 2804, 2805, 100],
      [46364, 0.3763888889, "", "", "", "", ""],
      ["銘柄コード", "6758.T"],
      ["日付", "時刻", "始値", "高値", "安値", "終値", "出来高"],
      ["2026/12/08", "09:01", 3600, 3601, 3599, 3600, 50],
    ];
    const texts = rows.map((r) => r.map((c, i) => (i === 0 && typeof c === "number" ? "2026/12/08" : String(c ?? ""))));
    const r = parseBars(rows, "1m", "start", undefined, texts);
    expect(r.items.map((b) => [b.code, b.t, b.o])).toEqual([
      ["7203", "2026-12-08T09:00:00", 2800],
      ["7203", "2026-12-08T09:01:00", 2805],
      ["6758", "2026-12-08T09:01:00", 3600],
    ]);
    expect(r.names).toEqual({ "7203": "トヨタ自動車" });
    expect(r.skipped).toBe(1);
    const end = parseBars(rows, "1m", "end");
    expect(end.items[0]!.t).toBe("2026-12-08T08:59:00");
    expect(barTimeHint(end.items)).toContain("直して");
    expect(barTimeHint(r.items)).toContain("正しい");
    const daily = parseBars([["日付", "始値", "高値", "安値", "終値", "出来高"], ["2026/12/07", 1, 2, 1, 2, 3]], "1d", undefined, "7203");
    expect(daily.items[0]).toMatchObject({ code: "7203", tf: "1d", t: "2026-12-07T00:00:00" });
  });

  it("現在値：時刻のない行は送らない", () => {
    const q = parseQuotes([
      ["銘柄コード", "銘柄名称", "現在値", "現在値詳細時刻", "最良買気配値", "最良売気配値"],
      [7203, "トヨタ自動車", 2805, 0.4479166667, 2804.5, 2805],
      [6758, "ソニーG", 3600, null, 3599, 3600],
    ], "2026-12-08");
    expect(q.items).toEqual([{ code: "7203", price: 2805, prev_close: null, bid: 2804.5, ask: 2805, as_of: "2026-12-08T10:45:00" }]);
    expect(q.skipped).toBe(1);
  });

  it("変わった値だけを送る", () => {
    const ch = new Changes();
    const p = { bars: [{ code: "7203", tf: "1m" as const, t: "2026-12-08T09:00:00", o: 1, h: 1, l: 1, c: 1, v: 1, va: null }], quotes: [], stocks: [] };
    expect(ch.diff(p).bars).toHaveLength(1);
    ch.mark(p);
    expect(ch.diff(p).bars).toHaveLength(0);
    expect(ch.diff({ ...p, bars: [{ ...p.bars[0]!, v: 2 }] }).bars).toHaveLength(1);
  });

  it("設定の確認とシートの集計", () => {
    expect(validateConfigs([])).toContain("1つ以上");
    expect(validateConfigs([{ sheet: "1分足", kind: "bars_1m" }])).toContain("開始");
    expect(validateConfigs([{ sheet: "日足", kind: "bars_1d", code: "abc" }])).toContain("銘柄コード");
    expect(validateConfigs([{ sheet: "1分足", kind: "bars_1m", barTime: "start" }])).toBeNull();
    const out = collect([{ sheet: "Q", kind: "quotes" }, { sheet: "なし", kind: "bars_1d" }],
      { Q: { values: [["銘柄コード", "現在値", "現在値時刻"], [7203, 1, "09:00:30"]] } }, "2026-12-08");
    expect(out.payload.quotes).toHaveLength(1);
    expect(out.report[1]!.hint).toBe("シートが見つかりません");
    expect(todayJst(new Date("2026-12-07T16:00:00Z"))).toBe("2026-12-08");
  });
});

describe("Excel アドインのマニフェスト", () => {
  it("アプリの URL から作り、値をエスケープする", () => {
    const req = new Request("http://internal:3000/excel-addin/manifest.xml", {
      headers: { "x-forwarded-host": "trade.example.com", "x-forwarded-proto": "https" },
    });
    const origin = originOf(req);
    expect(origin).toBe("https://trade.example.com");
    const xml = manifestXml(origin);
    expect(xml).toContain('<SourceLocation DefaultValue="https://trade.example.com/excel-addin"/>');
    expect(xml).toContain("<Permissions>ReadDocument</Permissions>");
    expect(manifestXml('https://a"<b')).not.toContain('a"<b');
  });
});
