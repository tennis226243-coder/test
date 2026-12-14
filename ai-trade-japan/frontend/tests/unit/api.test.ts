import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, post, setToken } from "@/lib/api";

function mockFetch(status: number, body: string) {
  const fn = vi.fn(async (_url: string, _init?: RequestInit) => new Response(status === 204 ? null : body, { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
  setToken("");
});

describe("api", () => {
  it("成功時は JSON を返し /api を前置する", async () => {
    const f = mockFetch(200, '{"ok":true}');
    await expect(api<{ ok: boolean }>("/health")).resolves.toEqual({ ok: true });
    expect(f.mock.calls[0]?.[0]).toBe("/api/health");
  });
  it("サーバーの detail を日本語メッセージとして使う", async () => {
    mockFetch(404, '{"detail":"銘柄が見つかりません"}');
    await expect(api("/stocks/0000")).rejects.toMatchObject({ status: 404, message: "銘柄が見つかりません" });
  });
  it("detail が無い場合はステータス別の文言", async () => {
    mockFetch(401, "");
    await expect(api("/x")).rejects.toMatchObject({ message: expect.stringContaining("合言葉") });
    mockFetch(503, "<html>");
    await expect(api("/x")).rejects.toMatchObject({ status: 503, message: expect.stringContaining("株価データ") });
  });
  it("接続失敗は ApiError(0)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("failed"); }));
    const err = await api("/x").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(0);
  });
  it("エラー応答の本文（更新中の run_id・待ち時間など）を保持する", async () => {
    mockFetch(409, '{"detail":"株価データを更新中です","run_id":7}');
    const err = (await post("/data/refresh").catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBe(409);
    expect(err.message).toBe("株価データを更新中です");
    expect((err.body as { run_id: number }).run_id).toBe(7);
  });
  it("壊れた JSON の成功応答はエラー", async () => {
    mockFetch(200, "not json");
    await expect(api("/x")).rejects.toMatchObject({ message: "サーバーの応答を読み取れません" });
  });
  it("204 は undefined", async () => {
    mockFetch(204, "");
    await expect(api("/x")).resolves.toBeUndefined();
  });
  it("トークンと Content-Type を付ける", async () => {
    setToken("secret");
    const f = mockFetch(200, "{}");
    await post("/trades", { a: 1 });
    const h = new Headers(f.mock.calls[0]?.[1]?.headers);
    expect(h.get("Authorization")).toBe("Bearer secret");
    expect(h.get("Content-Type")).toBe("application/json");
  });
});

describe("閲覧専用版のファイル名（backend/scripts/build_static.py と同じ規則）", () => {
  it("staticKey", async () => {
    const { staticKey } = await import("@/lib/api");
    expect(staticKey("/status")).toBe("status");
    expect(staticKey("/screening?v=3")).toBe("screening");
    expect(staticKey("/stocks/7203/bars?tf=5m")).toBe("stocks__7203__bars--tf-5m");
    expect(staticKey("/notifications?limit=100")).toBe("notifications--limit-100");
    expect(staticKey("/stocks/7203/forecast?steps=6&v=2")).toBe("stocks__7203__forecast--steps-6");
    expect(staticKey("/x?b=2&a=1")).toBe("x--a-1_b-2");
    expect(staticKey("/a b")).toBe("a~20b");
  });
});
