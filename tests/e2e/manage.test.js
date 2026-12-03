import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

const CHART = readFileSync(new URL('../../node_modules/chart.js/dist/chart.umd.js', import.meta.url), 'utf8');
const latest = JSON.parse(readFileSync(new URL('../fixtures/site-data/latest.json', import.meta.url), 'utf8'));
const watchlist = { indices: [{ symbol: '^N225', name: '日経平均', market: 'JP' }], indicators: [], stocks: [{ symbol: 'IONQ', name: 'IonQ', market: 'US' }, { symbol: 'XXXX', name: '存在しない', market: 'US' }] };
const b64 = (o) => Buffer.from(JSON.stringify(o, null, 2) + '\n', 'utf8').toString('base64');

// GitHub API の擬似サーバー。呼ばれた内容を calls に記録する
async function fakeGitHub(page, { status = {} } = {}) {
  const state = { file: structuredClone(watchlist), sha: 's1', calls: [] };
  await page.route('https://api.github.com/**', async (route) => {
    const req = route.request();
    const call = { method: req.method(), url: req.url(), auth: req.headers().authorization, body: req.postData() ? JSON.parse(req.postData()) : null };
    state.calls.push(call);
    const st = status[req.method()];
    if (st) return route.fulfill({ status: st, json: { message: 'x' } });
    if (req.method() === 'GET') return route.fulfill({ json: { content: b64(state.file), sha: state.sha } });
    if (req.method() === 'PUT') {
      state.file = JSON.parse(Buffer.from(call.body.content, 'base64').toString('utf8'));
      state.sha = 's2';
      return route.fulfill({ json: {} });
    }
    return route.fulfill({ status: 204, body: '' });
  });
  return state;
}

test.beforeEach(async ({ page }) => {
  await page.route('https://cdn.jsdelivr.net/**', (r) => r.fulfill({ contentType: 'text/javascript', body: CHART }));
  await page.route('**/data/latest.json', (r) => r.fulfill({ json: { ...latest, missing: [{ symbol: 'XXXX', name: '存在しない', kind: 'stock' }] } }));
});

test('トークン未設定なら作り方の案内と入力欄', async ({ page }) => {
  const gh = await fakeGitHub(page);
  await page.goto('/');
  const m = page.getByTestId('manage');
  await expect(m).toContainText('Only select repositories');
  await expect(m.locator('a[href="https://github.com/settings/personal-access-tokens/new"]')).toHaveCount(1);
  await expect(page.getByTestId('token-input')).toHaveAttribute('type', 'password');
  expect(gh.calls).toHaveLength(0);
});

test('トークンを保存すると登録銘柄が表示され、取得失敗の銘柄に注意が出る', async ({ page }) => {
  const gh = await fakeGitHub(page);
  await page.goto('/');
  await page.getByTestId('token-input').fill('github_pat_abc');
  await page.getByTestId('token-save').click();
  await expect(page.getByTestId('stock-item')).toHaveCount(2);
  await expect(page.locator('[data-testid=stock-item][data-symbol="XXXX"]')).toContainText('株価を取得できませんでした');
  await expect(page.getByTestId('manage-status')).toContainText('トークンを保存しました');
  expect(gh.calls[0].auth).toBe('Bearer github_pat_abc');
  expect(await page.evaluate(() => localStorage.getItem('githubToken'))).toBe('github_pat_abc');
});

test('銘柄を追加すると保存して更新を始める', async ({ page }) => {
  const gh = await fakeGitHub(page);
  await page.addInitScript(() => localStorage.setItem('githubToken', 'tok'));
  await page.goto('/');
  await expect(page.getByTestId('stock-item')).toHaveCount(2);
  await page.getByTestId('stock-symbol').fill('7203.t');
  await page.getByTestId('stock-name').fill('トヨタ自動車');
  await page.getByTestId('stock-add').click();
  await expect(page.getByTestId('manage-status')).toContainText('予測の更新を始めました');
  await expect(page.locator('[data-testid=stock-item][data-symbol="7203.T"]')).toContainText('次回の更新で反映');
  expect(gh.file.stocks.at(-1)).toEqual({ symbol: '7203.T', name: 'トヨタ自動車', market: 'JP' });
  expect(gh.calls.some((c) => c.method === 'POST' && c.url.endsWith('/actions/workflows/daily.yml/dispatches'))).toBe(true);
});

test('重複や不正なコードは保存しない', async ({ page }) => {
  const gh = await fakeGitHub(page);
  await page.addInitScript(() => localStorage.setItem('githubToken', 'tok'));
  await page.goto('/');
  await expect(page.getByTestId('stock-item')).toHaveCount(2);
  await page.getByTestId('stock-symbol').fill('ionq');
  await page.getByTestId('stock-name').fill('IonQ');
  await page.getByTestId('stock-add').click();
  await expect(page.getByTestId('manage-status')).toContainText('すでに登録');
  await page.getByTestId('stock-symbol').fill('トヨタ');
  await page.getByTestId('stock-add').click();
  await expect(page.getByTestId('manage-status')).toContainText('銘柄コードは');
  expect(gh.calls.some((c) => c.method === 'PUT')).toBe(false);
});

test('銘柄を削除できる（確認あり）', async ({ page }) => {
  const gh = await fakeGitHub(page);
  await page.addInitScript(() => localStorage.setItem('githubToken', 'tok'));
  await page.goto('/');
  page.once('dialog', (d) => d.accept());
  await page.locator('[data-testid=stock-remove][data-symbol="XXXX"]').click();
  await expect(page.getByTestId('stock-item')).toHaveCount(1);
  expect(gh.file.stocks.map((s) => s.symbol)).toEqual(['IONQ']);
});

test('トークンが無効なら分かるように伝える', async ({ page }) => {
  await fakeGitHub(page, { status: { GET: 401 } });
  await page.addInitScript(() => localStorage.setItem('githubToken', 'bad'));
  await page.goto('/');
  await expect(page.getByTestId('manage-status')).toContainText('トークンが無効');
});

test('localStorage が使えなくても止まらない', async ({ page }) => {
  await fakeGitHub(page);
  await page.addInitScript(() => {
    Storage.prototype.getItem = () => { throw new Error('blocked'); };
    Storage.prototype.setItem = () => { throw new Error('blocked'); };
  });
  await page.goto('/');
  await expect(page.getByTestId('asset-row').first()).toBeVisible();
  await page.getByTestId('token-input').fill('tok');
  await page.getByTestId('token-save').click();
  await expect(page.getByTestId('manage-status')).toContainText('ページを閉じるとトークンは消えます');
  await expect(page.getByTestId('stock-item')).toHaveCount(2);
});

test('取得できなかった銘柄はお知らせにも出る', async ({ page }) => {
  await fakeGitHub(page);
  await page.goto('/');
  await expect(page.getByTestId('notice')).toContainText('存在しない（XXXX）');
});
