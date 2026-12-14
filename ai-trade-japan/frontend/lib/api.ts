// バックエンド API の呼び出し。エラーは日本語のメッセージを持つ ApiError にそろえる。
//
// 閲覧専用版（GitHub Pages）では、GitHub Actions が作った JSON（data/ 以下）を読む。変更系の操作はできない。

/** 閲覧専用版（静的ファイル）として動いているか。 */
export const STATIC_MODE = process.env.NEXT_PUBLIC_STATIC === "1";
/** 公開先のパス（例 /test/ai-trade）。通常版は空。 */
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
export const STATIC_READONLY_MESSAGE = "閲覧専用版（GitHub Pages）のため、この操作はできません";

/**
 * API のパスを、閲覧専用版の JSON ファイル名にする（backend/scripts/build_static.py と同じ規則）。
 * 画面の再読み込み用の v は除き、ほかの値は名前順に並べる。
 */
export function staticKey(path: string): string {
  const [p, q = ""] = path.split("?", 2) as [string, string?];
  const params = new URLSearchParams(q);
  params.delete("v");
  const pairs = [...params.entries()].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  const base = p.replace(/^\/+/, "").replace(/\/+$/, "").replace(/\//g, "__") || "index";
  const tail = pairs.map(([k, v]) => `${k}-${v}`).join("_");
  return (tail ? `${base}--${tail}` : base).replace(/[^A-Za-z0-9_\-.]/g, (c) => `~${c.charCodeAt(0).toString(16)}`);
}

async function staticApi<T>(path: string, init: RequestInit): Promise<T> {
  if ((init.method ?? "GET").toUpperCase() !== "GET") throw new ApiError(STATIC_READONLY_MESSAGE, 405);
  const search = path.match(/^\/stocks\?q=(.*)$/);
  const key = search ? "stocks" : staticKey(path);
  let res: Response;
  try {
    res = await fetch(`${BASE_PATH}/data/${key}.json`, { cache: "no-cache" });
  } catch {
    throw new ApiError("データを読み込めません（通信を確認してください）", 0);
  }
  if (res.status === 404) throw new ApiError("閲覧専用版にはこのデータがありません", 404);
  if (!res.ok) throw new ApiError(`データを読み込めません（${res.status}）`, res.status);
  const body = (await res.json()) as unknown;
  if (body && typeof body === "object" && "__status" in body) {
    const b = body as { __status: number; detail?: unknown };
    throw new ApiError(typeof b.detail === "string" ? b.detail : `エラー（${b.__status}）`, b.__status, body);
  }
  if (search) {
    const q = decodeURIComponent(search[1] ?? "").trim();
    return (body as { code: string; name: string }[]).filter((s) => !q || s.code.includes(q) || s.name.includes(q)) as T;
  }
  return body as T;
}

const TOKEN_KEY = "atj.accessToken";
let memoryToken = "";

export function getToken(): string {
  try {
    return window.localStorage.getItem(TOKEN_KEY) ?? memoryToken;
  } catch {
    return memoryToken;
  }
}

export function setToken(token: string): void {
  memoryToken = token;
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // 保存できない環境（プライベートモード等）ではメモリにだけ保持
  }
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public body: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function messageFor(status: number, detail: unknown): string {
  if (typeof detail === "string" && detail) return detail;
  if (status === 401) return "合言葉（アクセス用トークン）が必要です。設定画面で入力してください";
  if (status === 404) return "見つかりませんでした";
  if (status === 409) return "現在の状態ではこの操作はできません";
  if (status === 422) return "入力内容を確認してください";
  if (status === 503) return "株価データを取得できません。しばらくしてから再読み込みしてください";
  if (status >= 500) return "サーバーでエラーが発生しました";
  return `エラーが発生しました（${status}）`;
}

export async function api<T>(path: string, init: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
  if (STATIC_MODE) return staticApi<T>(path, init);
  const { timeoutMs = 20000, ...rest } = init;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const headers = new Headers(rest.headers);
  if (rest.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { ...rest, headers, signal: controller.signal, cache: "no-store" });
  } catch (e) {
    const aborted = e instanceof DOMException && e.name === "AbortError";
    throw new ApiError(aborted ? "応答がありません（タイムアウト）" : "サーバーに接続できません", 0);
  } finally {
    clearTimeout(timer);
  }
  if (res.status === 204) return undefined as T;
  let body: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!res.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
    throw new ApiError(messageFor(res.status, detail), res.status, body);
  }
  if (body === null) throw new ApiError("サーバーの応答を読み取れません", res.status);
  return body as T;
}

export const post = <T>(path: string, data?: unknown) =>
  api<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });
export const put = <T>(path: string, data: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(data) });
export const patch = <T>(path: string, data: unknown) => api<T>(path, { method: "PATCH", body: JSON.stringify(data) });
export const del = (path: string) => api<void>(path, { method: "DELETE" });
