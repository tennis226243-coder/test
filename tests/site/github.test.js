import { normalizeStock, validateStock, encodeContent, decodeContent, createGitHubClient, addStock, removeStock, errorMessage } from '../../site/github.js';

const watchlist = {
  indices: [{ symbol: '^N225', name: '日経平均', market: 'JP' }],
  indicators: [{ symbol: 'JPY=X', name: 'ドル円' }],
  stocks: [{ symbol: 'IONQ', name: 'IonQ', market: 'US' }],
};

test('normalizeStock は大文字化し市場を判定する', () => {
  expect(normalizeStock({ symbol: ' 7203.t ', name: ' トヨタ自動車 ' })).toEqual({ symbol: '7203.T', name: 'トヨタ自動車', market: 'JP' });
  expect(normalizeStock({ symbol: 'nvda', name: 'NVIDIA' }).market).toBe('US');
});
test('validateStock', () => {
  const v = (symbol, name) => validateStock(normalizeStock({ symbol, name }), watchlist);
  expect(v('NVDA', 'NVIDIA')).toBeNull();
  expect(v('', 'x')).toMatch('銘柄コード');
  expect(v('NV DA', 'x')).toMatch('銘柄コード');
  expect(v('ABCDEFGHIJKLMNOPQRSTU', 'x')).toMatch('銘柄コード');
  expect(v('NVDA', '')).toMatch('表示名');
  expect(v('NVDA', 'あ'.repeat(41))).toMatch('表示名');
  expect(v('ionq', 'x')).toMatch('すでに登録');
  expect(v('^n225', 'x')).toMatch('すでに登録');
});
test('日本語を含む内容を base64 で往復できる', () => {
  const s = JSON.stringify(watchlist);
  expect(decodeContent(encodeContent(s))).toBe(s);
  expect(decodeContent(encodeContent(s).replace(/(.{60})/g, '$1\n'))).toBe(s);
});

function fakeGitHub({ putStatuses = [200], dispatchStatus = 204, getStatus = 200 } = {}) {
  const calls = [];
  let file = { content: encodeContent(JSON.stringify(watchlist, null, 2) + '\n'), sha: 'sha1' };
  const fetch = async (url, init = {}) => {
    const method = init.method ?? 'GET';
    calls.push({ url, method, headers: init.headers, body: init.body ? JSON.parse(init.body) : undefined });
    if (method === 'GET') return { ok: getStatus === 200, status: getStatus, json: async () => file };
    if (method === 'PUT') {
      const st = putStatuses.shift() ?? 200;
      if (st === 200) file = { content: JSON.parse(init.body).content, sha: 'sha' + (calls.length + 1) };
      return { ok: st === 200, status: st, json: async () => ({}) };
    }
    return { ok: dispatchStatus < 300, status: dispatchStatus, json: async () => ({}) };
  };
  return { fetch, calls, current: () => JSON.parse(decodeContent(file.content)) };
}
const client = (gh) => createGitHubClient({ token: 'tok', fetch: gh.fetch, owner: 'o', repo: 'r', branch: 'main', workflow: 'daily.yml' });

test('addStock は保存して daily を起動する', async () => {
  const gh = fakeGitHub();
  const r = await addStock(client(gh), { symbol: 'nvda', name: 'NVIDIA' });
  expect(r.stocks.map((s) => s.symbol)).toEqual(['IONQ', 'NVDA']);
  expect(gh.current().stocks.at(-1)).toEqual({ symbol: 'NVDA', name: 'NVIDIA', market: 'US' });
  expect(gh.current().indices).toEqual(watchlist.indices);
  const put = gh.calls.find((c) => c.method === 'PUT');
  expect(put.url).toBe('https://api.github.com/repos/o/r/contents/config/watchlist.json');
  expect(put.body).toMatchObject({ sha: 'sha1', branch: 'main' });
  expect(put.headers.Authorization).toBe('Bearer tok');
  const post = gh.calls.find((c) => c.method === 'POST');
  expect(post.url).toBe('https://api.github.com/repos/o/r/actions/workflows/daily.yml/dispatches');
  expect(post.body).toEqual({ ref: 'main' });
});
test('addStock は不正な入力を保存しない', async () => {
  const gh = fakeGitHub();
  await expect(addStock(client(gh), { symbol: 'IONQ', name: 'x' })).rejects.toThrow('すでに登録');
  expect(gh.calls.some((c) => c.method === 'PUT')).toBe(false);
});
test('保存が競合したら読み直して1回だけやり直す', async () => {
  const gh = fakeGitHub({ putStatuses: [409, 200] });
  await addStock(client(gh), { symbol: 'NVDA', name: 'NVIDIA' });
  expect(gh.calls.filter((c) => c.method === 'GET')).toHaveLength(2);
  expect(gh.current().stocks.map((s) => s.symbol)).toEqual(['IONQ', 'NVDA']);
});
test('removeStock', async () => {
  const gh = fakeGitHub();
  const r = await removeStock(client(gh), 'IONQ');
  expect(r.stocks).toEqual([]);
  expect(gh.current().stocks).toEqual([]);
});
test('起動に失敗しても保存は成功として dispatched=false を返す', async () => {
  const gh = fakeGitHub({ dispatchStatus: 403 });
  const r = await addStock(client(gh), { symbol: 'NVDA', name: 'NVIDIA' });
  expect(r.dispatched).toBe(false);
  expect(gh.current().stocks).toHaveLength(2);
});
test('errorMessage', () => {
  expect(errorMessage({ status: 401 })).toMatch('トークンが無効');
  expect(errorMessage({ status: 403 })).toMatch('権限');
  expect(errorMessage({ status: 404 })).toMatch('権限');
  expect(errorMessage(new TypeError('Failed to fetch'))).toMatch('通信');
});
