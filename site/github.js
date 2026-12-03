// サイトから GitHub 上の config/watchlist.json を書き換え、daily を起動する
// トークンは呼び出し側（ブラウザ）が渡す。ここでは保存しない。

const API = 'https://api.github.com';
const PATH = 'config/watchlist.json';
const SYMBOL_RE = /^[A-Z0-9.^=-]{1,20}$/;

export function normalizeStock({ symbol, name }) {
  const s = String(symbol ?? '').trim().toUpperCase();
  return { symbol: s, name: String(name ?? '').trim(), market: s.endsWith('.T') ? 'JP' : 'US' };
}

export function validateStock(stock, watchlist) {
  if (!SYMBOL_RE.test(stock.symbol)) return '銘柄コードは英数字と「.」「-」「^」「=」で20文字以内にしてください（例: 7203.T、NVDA）';
  if (!stock.name || stock.name.length > 40) return '表示名は1〜40文字で入力してください';
  const all = [...(watchlist.indices ?? []), ...(watchlist.stocks ?? [])];
  if (all.some((s) => s.symbol.toUpperCase() === stock.symbol)) return `${stock.symbol} はすでに登録されています`;
  return null;
}

export function encodeContent(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

export function decodeContent(b64) {
  const bin = atob(String(b64).replace(/\s/g, ''));
  return new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
}

class HttpError extends Error {
  constructor(status, what) {
    super(`${what}: HTTP ${status}`);
    this.status = status;
  }
}

export function errorMessage(err) {
  switch (err?.status) {
    case 401: return 'トークンが無効か、期限が切れています。設定から新しいトークンを登録してください。';
    case 403:
    case 404: return 'トークンの権限が足りません。対象リポジトリが「test」で、Contents と Actions が「Read and write」になっているか確認してください。';
    case 409:
    case 422: return '保存が競合しました。少し待ってからもう一度お試しください。';
    default:
      if (err instanceof TypeError) return 'GitHub と通信できませんでした。電波の状態を確認してください。';
      return err?.message ?? '不明なエラーが発生しました';
  }
}

export function createGitHubClient({ token, fetch, owner, repo, branch = 'main', workflow = 'daily.yml' }) {
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
  };
  const base = `${API}/repos/${owner}/${repo}`;
  return {
    async getWatchlist() {
      const res = await fetch(`${base}/contents/${PATH}?ref=${encodeURIComponent(branch)}`, { headers, cache: 'no-store' });
      if (!res.ok) throw new HttpError(res.status, '銘柄リストの読み込み');
      const body = await res.json();
      return { watchlist: JSON.parse(decodeContent(body.content)), sha: body.sha };
    },
    async saveWatchlist(watchlist, sha, message) {
      const res = await fetch(`${base}/contents/${PATH}`, {
        method: 'PUT',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify({ message, content: encodeContent(JSON.stringify(watchlist, null, 2) + '\n'), sha, branch }),
      });
      if (!res.ok) throw new HttpError(res.status, '銘柄リストの保存');
    },
    async dispatch() {
      const res = await fetch(`${base}/actions/workflows/${workflow}/dispatches`, {
        method: 'POST',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify({ ref: branch }),
      });
      return res.ok;
    },
  };
}

// 読み込み → 変更 → 保存。保存が競合（409）したら1回だけ読み直してやり直す
async function update(client, change, message) {
  for (let attempt = 1; ; attempt++) {
    const { watchlist, sha } = await client.getWatchlist();
    const next = change(watchlist);
    try {
      await client.saveWatchlist(next, sha, message);
      const dispatched = await client.dispatch().catch(() => false);
      return { stocks: next.stocks ?? [], dispatched };
    } catch (e) {
      if (e.status === 409 && attempt === 1) continue;
      throw e;
    }
  }
}

export function addStock(client, input) {
  const stock = normalizeStock(input);
  return update(client, (w) => {
    const error = validateStock(stock, w);
    if (error) throw new Error(error);
    return { ...w, stocks: [...(w.stocks ?? []), stock] };
  }, `銘柄を追加: ${stock.symbol} ${stock.name}`);
}

export function removeStock(client, symbol) {
  return update(client, (w) => ({ ...w, stocks: (w.stocks ?? []).filter((s) => s.symbol !== symbol) }), `銘柄を削除: ${symbol}`);
}
