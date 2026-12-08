// バックエンド API の呼び出し。エラーは日本語のメッセージを持つ ApiError にそろえる。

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
