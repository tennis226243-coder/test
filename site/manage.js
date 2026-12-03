// 「登録銘柄の管理」欄：トークンの設定と、銘柄の追加・削除
import { createGitHubClient, addStock, removeStock, errorMessage, normalizeStock } from './github.js';

const REPO = { owner: 'tennis226243-coder', repo: 'test', branch: 'main', workflow: 'daily.yml' };
const TOKEN_KEY = 'githubToken';
const TOKEN_URL = 'https://github.com/settings/personal-access-tokens/new';

// localStorage が使えない環境（プライベートモードなど）では、ページを開いている間だけ覚える
let memoryToken = null;
let storageWorks = true;
function loadToken() {
  try { return localStorage.getItem(TOKEN_KEY) ?? memoryToken; } catch { storageWorks = false; return memoryToken; }
}
function saveToken(token) {
  memoryToken = token;
  try { localStorage.setItem(TOKEN_KEY, token); storageWorks = true; } catch { storageWorks = false; }
}
function clearToken() {
  memoryToken = null;
  try { localStorage.removeItem(TOKEN_KEY); } catch { /* 使えない環境では何もしない */ }
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) node.append(c instanceof Node ? c : String(c));
  return node;
}

export function initManager(root, { latest, fetch = (...a) => window.fetch(...a) }) {
  const status = el('p', { class: 'manage-status', 'data-testid': 'manage-status', role: 'status' });
  const say = (msg, tone = '') => { status.textContent = msg; status.className = `manage-status ${tone}`; };
  const missing = new Set((latest?.missing ?? []).map((m) => m.symbol));
  const shown = new Set((latest?.assets ?? []).map((a) => a.symbol));

  function tokenForm() {
    const input = el('input', { type: 'password', autocomplete: 'off', placeholder: 'github_pat_…', 'data-testid': 'token-input', 'aria-label': 'GitHub のアクセストークン' });
    const save = el('button', { type: 'button', 'data-testid': 'token-save', text: '保存' });
    save.addEventListener('click', () => {
      const t = input.value.trim();
      if (!t) { say('トークンを入力してください', 'bad'); return; }
      saveToken(t);
      load(storageWorks ? 'トークンを保存しました（このブラウザの中だけに保存されます）' : 'このブラウザでは保存できないため、ページを閉じるとトークンは消えます', storageWorks ? 'good' : 'warn');
    });
    return el('div', { class: 'token-box' },
      el('p', { text: '銘柄を追加・削除するには、最初に一度だけ GitHub のアクセストークンを登録します。' }),
      el('ol', { class: 'small' },
        el('li', {}, el('a', { href: TOKEN_URL, target: '_blank', rel: 'noopener', text: 'トークンの作成画面' }), ' を開く'),
        el('li', { text: '「Token name」に「株価予想ボード」など分かる名前を入れ、有効期限を選ぶ' }),
        el('li', { text: '「Repository access」で「Only select repositories」を選び、「test」を選ぶ' }),
        el('li', { text: '「Permissions」の「Repository permissions」で「Contents」と「Actions」を「Read and write」にする' }),
        el('li', { text: '「Generate token」を押し、表示されたトークンをコピーして下に貼り付ける' })),
      el('div', { class: 'row' }, input, save));
  }

  function stockRow(s, client) {
    const note = missing.has(s.symbol) ? '⚠️ 株価を取得できませんでした（コードを確認してください）'
      : shown.has(s.symbol) ? '' : '次回の更新で反映されます';
    const del = el('button', { type: 'button', class: 'danger', 'data-testid': 'stock-remove', 'data-symbol': s.symbol, text: '削除' });
    del.addEventListener('click', async () => {
      if (!window.confirm(`${s.name}（${s.symbol}）を削除しますか？`)) return;
      await run(() => removeStock(client, s.symbol), `${s.name} を削除しました。`);
    });
    return el('li', { 'data-testid': 'stock-item', 'data-symbol': s.symbol },
      el('span', {}, el('strong', { text: s.name }), el('span', { class: 'tag', text: `${s.symbol}・${s.market === 'JP' ? '日本' : '米国'}` }),
        note ? el('span', { class: `tag note ${missing.has(s.symbol) ? 'warn-text' : ''}`, text: note }) : null),
      del);
  }

  let busy = false;
  let client = null;
  let stocks = [];

  async function run(action, doneMsg) {
    if (busy) return;
    busy = true;
    root.querySelectorAll('button, input').forEach((b) => { b.disabled = true; });
    say('GitHub に保存しています…');
    try {
      const r = await action();
      stocks = r.stocks;
      draw(r.dispatched
        ? `${doneMsg} 予測の更新を始めました。2〜3分後にこのページを再読み込みしてください。`
        : `${doneMsg} ただし更新の自動起動に失敗しました（トークンの Actions 権限を確認してください）。明朝の自動更新で反映されます。`, r.dispatched ? 'good' : 'warn');
    } catch (e) {
      busy = false;
      root.querySelectorAll('button, input').forEach((b) => { b.disabled = false; });
      say(e.status ? errorMessage(e) : e instanceof TypeError ? errorMessage(e) : e.message, 'bad');
      return;
    }
    busy = false;
  }

  function addForm() {
    const symbol = el('input', { type: 'text', placeholder: '銘柄コード（例: 7203.T、NVDA）', 'data-testid': 'stock-symbol', autocapitalize: 'characters', 'aria-label': '銘柄コード' });
    const name = el('input', { type: 'text', placeholder: '表示名（例: トヨタ自動車）', 'data-testid': 'stock-name', 'aria-label': '表示名' });
    const add = el('button', { type: 'button', 'data-testid': 'stock-add', text: '追加' });
    add.addEventListener('click', () => {
      const s = normalizeStock({ symbol: symbol.value, name: name.value });
      run(() => addStock(client, s), `${s.name}（${s.symbol}）を追加しました。`);
    });
    return el('div', {},
      el('div', { class: 'row' }, symbol, name, add),
      el('p', { class: 'muted small', text: '日本株は証券コードの後ろに「.T」を付けます（例: トヨタ → 7203.T）。米国株はティッカー（例: NVDA）です。表示名はニュースの検索語にも使われます。' }));
  }

  function draw(msg = '', tone = '') {
    const token = loadToken();
    if (!token) {
      root.replaceChildren(tokenForm(), status);
      say(msg, tone);
      return;
    }
    client = createGitHubClient({ token, fetch, ...REPO });
    const clear = el('button', { type: 'button', class: 'link', 'data-testid': 'token-clear', text: 'トークンを削除' });
    clear.addEventListener('click', () => { clearToken(); stocks = []; draw('トークンを削除しました'); });
    const list = el('ul', { class: 'stock-list', 'data-testid': 'stock-list' }, stocks.map((s) => stockRow(s, client)));
    root.replaceChildren(list, addForm(), status, el('p', { class: 'muted small' }, 'トークンはこのブラウザの中だけに保存されています。', clear));
    say(msg, tone);
  }

  async function load(doneMsg = '', doneTone = '') {
    if (!loadToken()) { draw(); return; }
    draw('登録銘柄を読み込んでいます…');
    try {
      stocks = (await client.getWatchlist()).watchlist.stocks ?? [];
      draw(doneMsg || (stocks.length ? '' : 'まだ登録銘柄がありません'), doneTone);
    } catch (e) {
      draw(errorMessage(e), 'bad');
    }
  }

  load();
}
