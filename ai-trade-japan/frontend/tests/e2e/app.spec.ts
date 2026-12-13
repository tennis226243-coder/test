import { expect, test, type Page } from "@playwright/test";

async function toast(page: Page, text: string | RegExp) {
  await expect(page.getByTestId("toast").filter({ hasText: text })).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test("起動直後はデータ未取得 → 株価データ更新で取得・判定", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("data-notice")).toContainText("株価データ更新");
  await expect(page.getByTestId("refresh-finished")).toContainText("未更新");
  const btn = page.getByTestId("refresh-button");
  await btn.click();
  await expect(btn).toBeDisabled(); // 実行中は押せない（二重実行の防止）
  await expect(page.getByTestId("refresh-result")).toHaveAttribute("data-status", "done", { timeout: 60_000 });
  await expect(btn).toBeEnabled();
  await expect(page.getByTestId("ok-count")).toHaveText("28");
  await expect(page.getByTestId("refresh-summary")).toContainText("AI銘柄選定をやり直しました");
  await expect(page.getByTestId("data-kind")).toHaveText("サンプルデータ");
  // 更新結果はデータの種類ごとに分けて表示する（サンプルは取引中のリアルタイム判定に使えない）
  const kindResult = page.getByTestId("data-kind-result").first();
  await expect(kindResult).toHaveAttribute("data-kind", "sample");
  await expect(kindResult).toHaveAttribute("data-status", "updated");
  await expect(kindResult).toContainText("開発・画面テストのみ");
  await expect(kindResult).toContainText("取引中のリアルタイム判定：不可");
  await expect(kindResult).toContainText("対象日2026/12/08");
  await expect(page.getByTestId("sources")).toContainText("サンプル（合成データ）");
  await toast(page, /28銘柄の株価データを更新しました/);
  await expect(page.getByTestId("data-notice")).toContainText("サンプル");
  await expect(page.getByTestId("indices")).toContainText("TOPIX");
});

test("ホーム：相場概況と下部タブの移動", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("page-home")).toBeVisible();
  await expect(page.getByTestId("data-status")).toContainText("サンプル");
  await expect(page.getByTestId("indices")).toContainText("TOPIX");
  for (const [tab, pageId] of [
    ["screening", "page-screening"],
    ["analysis", "page-analysis"],
    ["watchlist", "page-watchlist"],
    ["portfolio", "page-portfolio"],
    ["home", "page-home"],
  ] as const) {
    await page.getByTestId(`tab-${tab}`).click();
    await expect(page.getByTestId(pageId)).toBeVisible();
  }
  await page.getByTestId("nav-settings").click();
  await expect(page.getByTestId("page-settings")).toBeVisible();
  await page.getByTestId("nav-notifications").click();
  await expect(page.getByTestId("page-notifications")).toBeVisible();
});

test("モード切替と銘柄選定 → 売買分析 → AI解説", async ({ page }) => {
  await page.goto("/screening");
  await page.getByTestId("mode-aggressive").click();
  await expect(page.getByTestId("mode-aggressive")).toHaveAttribute("aria-checked", "true");
  await toast(page, /積極/);
  const first = page.getByTestId("candidate").first();
  await expect(first).toBeVisible();
  await first.click();
  await expect(page.getByTestId("page-analysis-detail")).toBeVisible();
  await expect(page.getByTestId("plan-entry")).toContainText("〜");
  await expect(page.getByTestId("gates")).toBeVisible();
  await expect(page.getByTestId("price-chart")).toBeVisible();
  await page.getByTestId("tf-15m").click();
  await page.getByTestId("explain").click();
  await expect(page.getByTestId("explanation-summary")).not.toBeEmpty();
  await expect(page.getByTestId("explanation")).toContainText("定型文");
});

test("銘柄コード入力と存在しない銘柄のエラー表示", async ({ page }) => {
  await page.goto("/analysis");
  await expect(page.getByTestId("code-go")).toBeDisabled();
  await page.getByTestId("code-input").fill("7203");
  await page.getByTestId("code-go").click();
  await expect(page.getByTestId("stock-name")).toHaveText("トヨタ自動車");
  await page.goto("/analysis/0000");
  await expect(page.getByTestId("error")).toContainText("銘柄が見つかりません");
});

test("個別銘柄の株価を取得（データの種類と時刻を表示）", async ({ page }) => {
  await page.goto("/analysis");
  await expect(page.getByTestId("code-fetch")).toBeDisabled();
  await page.getByTestId("code-input").fill("6758");
  await page.getByTestId("code-fetch").click();
  const card = page.getByTestId("fetch-result");
  await expect(card).toContainText("ソニー");
  await expect(page.getByTestId("fetch-price")).toContainText("円");
  await expect(page.getByTestId("fetch-state")).toHaveText("サンプルデータ");
  await expect(page.getByTestId("fetch-as-of")).toContainText("時点");
  await expect(card).toContainText("実際の株価ではありません");
  await page.getByTestId("fetch-open").click();
  await expect(page.getByTestId("stock-name")).toContainText("ソニー");
  // 存在しない銘柄
  await page.goto("/analysis");
  await page.getByTestId("code-input").fill("0000");
  await page.getByTestId("code-fetch").click();
  await expect(page.getByTestId("fetch-error")).toContainText("銘柄が見つかりません");
});

test("取引を記録 → 保有中 → 決済 → 履歴と損益", async ({ page }) => {
  await page.goto("/analysis/7203");
  await page.getByTestId("open-trade-form").click();
  await page.getByTestId("trade-dir-buy").click();
  await page.getByTestId("trade-price").fill("2850");
  await page.getByTestId("trade-shares").fill("100");
  await page.getByTestId("trade-submit").click();
  await expect(page).toHaveURL(/\/portfolio$/);
  const open = page.getByTestId("open-trade");
  await expect(open).toHaveCount(1);
  await open.getByTestId("open-close-form").click();
  await page.getByTestId("close-price").fill("2900");
  await page.getByTestId("close-submit").click();
  await expect(page.getByTestId("closed-trade")).toHaveCount(1);
  await expect(page.getByTestId("open-trade")).toHaveCount(0);
  // (2900-2850)*100 = 5,000円 から手数料を引いた値（プラス）
  await expect(page.getByTestId("realized-total")).toContainText("+");
  await expect(page.getByTestId("win-rate")).toContainText("100");
  await page.getByTestId("run-review").click();
  await expect(page.getByTestId("review-narrative").first()).not.toBeEmpty();
});

test("ウォッチリストの追加と削除", async ({ page }) => {
  await page.goto("/watchlist");
  await page.getByTestId("watch-search").fill("ソニー");
  await page.getByTestId("watch-search-go").click();
  await page.getByTestId("watch-add-6758").click();
  const item = page.locator('[data-testid="watch-item"][data-code="6758"]');
  await expect(item).toBeVisible();
  page.once("dialog", (d) => void d.accept());
  await item.getByTestId("watch-remove").click();
  await expect(item).toHaveCount(0);
});

test("設定の保存と入力チェック", async ({ page }) => {
  await page.goto("/settings");
  await expect(page.getByTestId("health")).toContainText("サンプル");
  const capital = page.getByTestId("setting-capital");
  await expect(capital).not.toHaveValue("");
  await capital.fill("2000000");
  await page.getByTestId("notify-volume_surge").uncheck();
  await page.getByTestId("settings-save").click();
  await toast(page, "設定を保存しました");
  await page.reload();
  await expect(page.getByTestId("setting-capital")).toHaveValue("2000000");
  await expect(page.getByTestId("notify-volume_surge")).not.toBeChecked();
  // サーバー側の検証エラーが日本語で表示される
  await page.getByTestId("setting-max_loss_per_trade_pct").fill("50");
  await page.getByTestId("settings-save").click();
  await expect(page.getByTestId("toast").last()).not.toContainText("保存しました");
});

test("バックテストの実行と結果表示", async ({ page }) => {
  await page.goto("/settings");
  await page.getByTestId("link-backtest").click();
  await expect(page.getByTestId("page-backtest")).toBeVisible();
  await page.getByTestId("bt-mode-aggressive").click();
  await page.getByTestId("bt-days").selectOption("3");
  await page.getByTestId("bt-run").click();
  await expect(page.getByTestId("bt-result")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("bt-trades")).not.toBeEmpty();
  await expect(page.getByTestId("bt-gross-profit")).not.toBeEmpty();
  await expect(page.getByTestId("bt-sample-notice")).toBeVisible();
  // 慎重と積極の比較
  await page.getByTestId("bt-mode-compare").click();
  await page.getByTestId("bt-days").selectOption("1");
  await page.getByTestId("bt-run").click();
  await expect(page.getByTestId("bt-compare")).toBeVisible({ timeout: 45_000 });
  await expect(page.getByTestId("bt-cautious-trades")).toBeVisible();
  await expect(page.getByTestId("bt-aggressive-trades")).toBeVisible();
  // サンプルと実データの成績は分けて表示する
  await page.getByTestId("bt-kind-real").click();
  await expect(page.getByText("実データでの実行はまだありません")).toBeVisible();
});

test("株価の予想レンジ（統計的な目安・過去の検証つき）", async ({ page }) => {
  await page.goto("/analysis/7203");
  const fc = page.getByTestId("forecast");
  await expect(page.getByTestId("forecast-chart")).toBeVisible();
  await expect(page.getByTestId("forecast-summary")).toContainText("68%");
  await expect(page.getByTestId("forecast-calibration")).toContainText("サンプルデータでの結果");
  await expect(fc).toContainText("保証するものではありません");
  await page.getByTestId("forecast-h-12").click();
  await expect(page.getByTestId("forecast-h-12")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("forecast-table")).toBeVisible();
});

test("AI総合予測（AITJ・6つの予測期間・未取得の表示）", async ({ page }) => {
  test.setTimeout(180_000);
  await page.goto("/analysis/7203");
  const panel = page.getByTestId("ai-forecast");
  await panel.scrollIntoViewIfNeeded();
  // 初回はモデルの学習が終わるまで「学習中」を表示し、終わると予測が出る
  await expect(page.getByTestId("ai-h-detail")).toBeVisible({ timeout: 150_000 });
  await expect(page.getByTestId("ai-model-status")).toContainText("未承認");
  await expect(page.getByTestId("ai-sample")).toContainText("実際の成績ではありません");
  await expect(page.getByTestId("ai-dfi")).toContainText("データ信頼度");
  await expect(page.getByTestId("aitj-R")).toContainText("未取得");
  await expect(page.getByTestId("aitj-F")).toContainText("未取得");
  await expect(page.getByTestId("aitj-N")).toContainText("未取得");
  await expect(page.getByTestId("ai-range")).toContainText("95%");
  await page.getByTestId("ai-h-5m").click();
  await expect(page.getByTestId("ai-h-5m")).toHaveAttribute("aria-checked", "true");
  await expect(page.getByTestId("ai-p-up")).toContainText("%");
  await page.getByTestId("ai-domains").locator("summary").click();
  await expect(page.getByTestId("domain-news")).toHaveText("未取得");
  await expect(page.getByTestId("domain-macro")).toHaveText("未取得");
  await expect(panel).toContainText("自動で発注することはありません");
});

test("研究画面（モデルの検証・承認制）", async ({ page }) => {
  await page.goto("/settings");
  await page.getByTestId("link-research").click();
  await expect(page.getByTestId("page-research")).toBeVisible();
  await expect(page.getByTestId("research-active")).toContainText("基準モデル");
  await expect(page.getByTestId("research-start")).toBeEnabled();
  await expect(page.getByTestId("page-research")).toContainText("既存の売買ロジック（100点スコア・売買計画）は変わりません");
});

test("無料データ：キーを貼り付けて保存（値は画面に戻らない）", async ({ page }) => {
  const key = "abcdefghijklmnopqrstuvwxyz123456";
  await page.goto("/settings");
  await page.getByTestId("link-free-data").click();
  await expect(page.getByTestId("page-free-data")).toBeVisible();
  await expect(page.getByTestId("free-key-state-FRED_API_KEY")).toHaveText("未設定");
  await expect(page.getByTestId("free-fetch")).toBeDisabled();
  await page.getByTestId("free-key-input-FRED_API_KEY").fill("wrong");
  await page.getByTestId("free-key-save-FRED_API_KEY").click();
  await expect(page.getByText("FRED の API キーの形式が正しくありません")).toBeVisible();
  await page.getByTestId("free-key-input-FRED_API_KEY").fill(key);
  await page.getByTestId("free-key-save-FRED_API_KEY").click();
  await expect(page.getByTestId("free-key-state-FRED_API_KEY")).toHaveText("設定済み（アプリに保存）");
  await expect(page.getByTestId("free-key-input-FRED_API_KEY")).toHaveValue("");
  await expect(page.getByTestId("free-fetch")).toBeEnabled();
  await page.reload();
  await expect(page.getByTestId("free-key-state-FRED_API_KEY")).toHaveText("設定済み（アプリに保存）");
  expect(await page.content()).not.toContain(key);
  await page.getByText("アプリに保存したキーを削除").click();
  await expect(page.getByTestId("free-key-state-FRED_API_KEY")).toHaveText("未設定");
});

test("CSV の取り込みと RSS 中継の案内", async ({ page }) => {
  await page.goto("/settings");
  await page.getByTestId("link-import").click();
  await expect(page.getByTestId("page-import")).toBeVisible();
  await expect(page.getByTestId("csv-disabled")).toBeVisible(); // e2e のサーバーはサンプルのみ
  await expect(page.getByTestId("bridge-state")).toHaveText("未設定");
  const csv = "日付,始値,高値,安値,終値,出来高\n2026/12/03,2800,2820,2790,2810,1000\n2026/12/04,2810,2830,2800,2820,1100\n2026/12/06,1,1,1,1,1\n";
  await page.getByTestId("csv-file").setInputFiles({ name: "t.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByTestId("csv-code").fill("7203");
  await page.getByTestId("csv-submit").click();
  await expect(page.getByTestId("csv-result")).toContainText("1銘柄・2行を取り込みました");
  await expect(page.getByTestId("csv-result")).toContainText("取引日ではない日付");
  await expect(page.getByTestId("csv-list")).toContainText("トヨタ自動車（7203）");
  await expect(page.getByTestId("csv-list")).toContainText("日足 2本");
  await page.getByTestId("csv-tf-1m").click();
  await page.getByTestId("csv-submit").click();
  await expect(page.getByText("1分足の時刻が足の「開始」か「終了」かを選んでください")).toBeVisible();
  await page.getByTestId("csv-list").getByText("削除").click();
  await expect(page.getByTestId("csv-list")).toContainText("まだ取り込んでいません");
  const r = await page.request.get("/api/bridge/files/rss_bridge.py");
  expect(r.ok()).toBeTruthy();
});

test("Excel アドイン：Excel の外では案内を出し、偽の Excel で読み取りと送信を確認", async ({ page }) => {
  // Excel の外（Office.js を読めない）
  await page.route("https://appsforoffice.microsoft.com/**", (r) => r.abort());
  await page.goto("/excel-addin");
  await expect(page.getByTestId("addin-outside-excel")).toBeVisible();
  await expect(page.getByTestId("tab-home")).toHaveCount(0); // 作業ウィンドウでは下のメニューを出さない
  const m = await page.request.get("/excel-addin/manifest.xml");
  expect(await m.text()).toContain('<SourceLocation DefaultValue="http://localhost:3000/excel-addin"/>');

  // 偽の Office.js（Excel の中で開いた状態を再現。実際の Excel ではありません）
  await page.unroute("https://appsforoffice.microsoft.com/**");
  await page.route("https://appsforoffice.microsoft.com/**", (r) =>
    r.fulfill({
      contentType: "application/javascript",
      body: `
        const sheets = { "1分足": { values: [["銘柄コード", 7203], ["日付","時刻","始値","高値","安値","終値","出来高"],
          [46363, 0.375, 2800, 2810, 2795, 2805, 1200], [46363, 0.3756944444, 2805, 2806, 2804, 2805, 100]],
          text: [["銘柄コード","7203"],["日付","時刻","始値","高値","安値","終値","出来高"],
          ["2026/12/07","9:00","2800","2810","2795","2805","1200"],["2026/12/07","9:01","2805","2806","2804","2805","100"]] } };
        window.Office = { onReady: () => Promise.resolve({ host: "Excel" }) };
        window.Excel = { run: async (fn) => fn({
          workbook: { worksheets: { items: Object.keys(sheets).map((name) => ({ name })), load() {},
            getItemOrNullObject(n) { return { name: n, isNullObject: !(n in sheets), load() {},
              getUsedRangeOrNullObject() { return { isNullObject: false, values: sheets[n]?.values ?? [], text: sheets[n]?.text ?? [], load() {} }; } }; } } },
          sync: async () => {} }) };`,
    }),
  );
  await page.goto("/excel-addin");
  await page.getByTestId("addin-add").click();
  await page.getByTestId("addin-sheet-0").selectOption("1分足");
  await page.getByTestId("addin-check-btn").click();
  await expect(page.getByTestId("addin-log")).toContainText("開始");
  await page.getByTestId("addin-bartime-0").selectOption("start");
  await page.getByTestId("addin-check-btn").click();
  await expect(page.getByTestId("addin-check")).toContainText("読み取り 2行");
  await expect(page.getByTestId("addin-check")).toContainText("正しい");
  // アプリの転送（/api）を通る送信は、合言葉のないサーバーでは受け付けない
  await page.getByTestId("addin-start").click();
  await expect(page.getByTestId("addin-log")).toContainText("合言葉");
});

test("銘柄のデータ品質と外部リンク（自動取得しない）", async ({ page }) => {
  await page.goto("/analysis/7203");
  await expect(page.getByTestId("stock-quality")).toContainText("サンプル");
  await expect(page.getByTestId("stock-quality")).toContainText("最終取得");
  await expect(page.getByTestId("data-kind-label")).toHaveText("データ種別：サンプルデータ");
  await expect(page.getByTestId("data-usage")).toContainText("開発・画面テストのみ");
  await expect(page.getByTestId("realtime-judgement")).toHaveText("取引中のリアルタイム判定：不可");
  const links = page.getByTestId("stock-links");
  await expect(links).toContainText("自動取得していません");
  await expect(links.getByRole("link").first()).toHaveAttribute("rel", /noopener/);
});

test("日次更新の分足データはリアルタイムとして表示しない（APIの応答を差し替えて画面だけ確認）", async ({ page }) => {
  // e2e のバックエンドはサンプルデータのため、J-Quants 分足（日次更新）の状態は応答を書き換えて表示を確かめる
  const eod = {
    state: "eod_minute",
    kind: "eod_minute",
    kind_label: "日次更新の分足データ",
    minute_target_date: "2026-12-07",
    daily_target_date: "2026-12-07",
    usage: "過去分析・バックテスト（日次更新のため、取引中の判定には使いません）",
    realtime_judgement: false,
    message: "日次更新の分足データです（リアルタイムではありません）",
  };
  await page.route("**/api/analysis/7203*", async (route) => {
    const j = await (await route.fetch()).json();
    await route.fulfill({
      json: {
        ...j,
        available: false,
        daily_summary: null,
        reason: "このデータは日次更新の分足（対象日 12/07）で、リアルタイムではありません。",
        data: { ...j.data, ...eod },
      },
    });
  });
  await page.route("**/api/stocks/7203/bars*", async (route) => {
    const j = await (await route.fetch()).json();
    await route.fulfill({ json: { ...j, target_date: "2026-12-07", data: { ...(j.data ?? {}), ...eod } } });
  });
  await page.goto("/analysis/7203");
  await expect(page.getByTestId("stock-state")).toHaveText("日次更新の分足データ");
  await expect(page.getByTestId("stock-state")).not.toHaveText(/リアルタイム/);
  await expect(page.getByTestId("target-date")).toHaveText("対象日：2026/12/07");
  await expect(page.getByTestId("realtime-judgement")).toHaveText("取引中のリアルタイム判定：不可");
  await expect(page.getByTestId("data-usage")).toContainText("バックテスト");
  await expect(page.getByTestId("not-available")).toContainText("リアルタイムではありません");
  await expect(page.getByTestId("chart-target")).toContainText("対象日 2026/12/07");
  await expect(page.getByTestId("plan-entry")).toHaveCount(0); // エントリー条件を出さない
});

test("株価データの設定（自動更新・遅延データ・提供元）", async ({ page }) => {
  await page.goto("/settings");
  const sec = page.getByTestId("data-settings");
  await expect(sec).toBeVisible();
  await expect(page.getByTestId("refresh-interval-0")).toBeChecked();
  await page.getByTestId("refresh-interval-60").check();
  await page.getByTestId("delayed-policy").selectOption("exclude");
  await expect(page.getByTestId("source-priority")).toContainText("サンプル（合成データ）");
  await page.getByTestId("settings-save").click();
  await toast(page, "設定を保存しました");
  await page.reload();
  await expect(page.getByTestId("refresh-interval-60")).toBeChecked();
  await expect(page.getByTestId("delayed-policy")).toHaveValue("exclude");
  await page.getByTestId("refresh-interval-0").check();
  await page.getByTestId("settings-save").click();
  await toast(page, "設定を保存しました");
});

test("走査で通知が作られ、既読にできる", async ({ page }) => {
  await page.goto("/screening");
  await page.getByTestId("scan").click();
  await toast(page, /走査しました|新しい通知/);
  await page.goto("/notifications");
  const notices = page.getByTestId("notice");
  if ((await notices.count()) > 0) {
    await page.getByTestId("read-all").click();
    await expect(page.getByTestId("read-all")).toBeDisabled();
  } else {
    await expect(page.getByTestId("page-notifications")).toContainText("通知");
  }
});

test("存在しないページ", async ({ page }) => {
  await page.goto("/no-such-page");
  await expect(page.getByText("ページが見つかりません")).toBeVisible();
  await page.getByRole("link", { name: "ホームへ戻る" }).click();
  await expect(page.getByTestId("page-home")).toBeVisible();
});
