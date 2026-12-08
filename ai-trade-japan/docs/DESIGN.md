# AI TRADE JAPAN 設計書

日本株（東証プライム・スタンダード・グロース）のデイトレードを支援するスマートフォン向け PWA。
**自動発注は行いません。** 売買の判断と発注は利用者が自分で行います。投資助言ではありません。

## 1. システム全体のアーキテクチャ

```
[スマホ (PWA)]
  Next.js (App Router) + TypeScript + Tailwind + Lightweight Charts
  Service Worker（オフライン画面・Web Push 受信）
        │  HTTPS (REST /api/*)  +  WebSocket (/ws/stream)
        ▼
[バックエンド] Python 3.13 / FastAPI
  ├ data/providers   株価データ取得（差し替え可能）
  │    SampleProvider（API 契約なしで動く合成データ。画面に「サンプル」と表示）
  │    JQuantsProvider（J-Quants API。契約と認証情報が必要）
  ├ core             指標計算・スクリーニング・スコア・売買計画・資金管理・バックテスト・反省会集計
  │                  （すべてプログラムで計算。AI は数値を作らない）
  ├ ai               LLM（Claude API）による説明文。出力を検証し、不合格ならテンプレート文に切替
  ├ services         シグナル走査（定期実行）・通知判定と重複防止・Web Push・WebSocket 配信
  └ db               SQLAlchemy（ローカル: SQLite / 本番: Supabase PostgreSQL）
        │
        ├─ 株価データ API（J-Quants 等。キーはバックエンドの環境変数のみ）
        ├─ Anthropic API（キーはバックエンドの環境変数のみ）
        └─ Web Push サービス（VAPID 秘密鍵はバックエンドのみ）
```

- API キー類はすべてバックエンドの環境変数に置き、フロントエンドには渡さない。
- フロントエンドは同じオリジンの `/api/*` を呼び、Next.js の rewrites でバックエンドへ転送する。
- 変更系の API は `APP_ACCESS_TOKEN`（個人用の合言葉）を設定すると `Authorization: Bearer` が必須になる。
- データの状態は必ず「リアルタイム / 遅延 / サンプル / エラー」と更新時刻を返す。最終更新が古いデータを最新として扱わない。

## 2. 画面一覧と画面遷移

下部タブ（片手操作のため画面下に固定、各ボタン高さ 56px 以上）

| タブ | パス | 内容 |
|---|---|---|
| ① ホーム | `/` | 日経平均・TOPIX、市場動向（値上がり/値下がり数・売買代金）、注目銘柄、本日の AI シグナル、本日の損益、モード切替、データ状態 |
| ② AI銘柄選定 | `/screening` | ランキング（最大10件）、スクリーニング条件の内訳、AIスコア、モード切替 |
| ③ AI売買分析 | `/analysis` → `/analysis/[code]` | 買い候補・売り候補一覧 → 詳細（チャート 1/3/5/15/30分・日足、エントリー・利確・損切、推奨株数、必要資金、想定損益、R:R、根拠、AI 解説） |
| ④ ウォッチリスト | `/watchlist` | 登録・削除、現在値と AI 判定 |
| ⑤ 資産・取引履歴 | `/portfolio` | 資金、損益、勝率、取引履歴（記録・決済）、AI反省会 |

その他：`/settings`（資金管理・手数料・スリッページ・通知・アクセス用合言葉）、`/backtest`（バックテスト）、`/notifications`（通知一覧）。ヘッダーの歯車・ベルから遷移。

```
ホーム ─ 注目銘柄/シグナル ─▶ 分析詳細 ─▶ 「取引を記録」▶ 資産・取引履歴
  │                              ▲
AI銘柄選定 ─ 行をタップ ──────────┘
ウォッチリスト ─ 行をタップ ─────┘
資産・取引履歴 ─ 「反省会を実行」▶ 反省会結果 ─ 提案を承認/却下
ヘッダー ─ ベル ▶ 通知一覧 ─ タップ ▶ 分析詳細
ヘッダー ─ 歯車 ▶ 設定 / バックテスト
```

## 3. データベース設計

| テーブル | 主な列 | 用途 |
|---|---|---|
| `app_settings` | id(=1), data(JSON), updated_at | モード・資金・資金管理・手数料・通知設定 |
| `watchlist_items` | id, code(UNIQUE), note, created_at | ウォッチリスト |
| `signals` | id, trade_date, code, mode, direction, score, label, entry_low, entry_high, take_profit, stop_loss, shares, payload(JSON), status(active/invalidated/closed), created_at, updated_at（UNIQUE: trade_date+code+mode+direction） | 走査で出た候補 |
| `trades` | id, code, name, direction, mode, signal_id, entry_price, exit_price, shares, fee, opened_at, closed_at, planned_entry_low/high, planned_tp, planned_sl, exit_reason, pnl, note | 手入力の取引記録（自動発注はしない） |
| `notifications` | id, dedupe_key(UNIQUE), type, code, title, body, created_at, read | 通知（同じ内容は重複保存しない） |
| `push_subscriptions` | id, endpoint(UNIQUE), p256dh, auth, created_at | Web Push の購読 |
| `reviews` | id, created_at, period_from, period_to, stats(JSON), narrative, narrative_source | AI反省会 |
| `review_proposals` | id, review_id, key, current_value, proposed_value, reason, status(pending/approved/rejected), decided_at | 反省会の改善提案（承認時のみ設定を変更） |
| `backtest_runs` | id, created_at, params(JSON), metrics(JSON), trades(JSON) | バックテスト結果 |
| `ai_explanations` | id, cache_key(UNIQUE), source(llm/template), content(JSON), created_at | AI 解説のキャッシュ |

Supabase 用の SQL は `supabase/migrations/0001_init.sql`（モデル定義から生成）。

## 4. API 設計（すべて `/api` 配下、JSON）

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/health` | 稼働確認・データ提供元・AI 設定の有無 |
| GET | `/market/overview` | 指数・市場動向・データ状態 |
| GET | `/stocks/{code}` | 銘柄情報と現在値 |
| GET | `/stocks/{code}/bars?tf=1m\|3m\|5m\|15m\|30m\|1d` | ローソク足 + 指標 |
| GET | `/screening?mode=cautious\|aggressive` | 候補ランキング（最大10件）と除外理由の集計 |
| GET | `/analysis/{code}?mode=` | 売買分析（スコア内訳・売買計画・根拠） |
| POST | `/analysis/{code}/explain?mode=` | AI 解説（検証済み。失敗時はテンプレート） |
| GET/PUT | `/settings` | 設定の取得・更新（値の範囲を検証） |
| GET/POST/DELETE | `/watchlist`, `/watchlist/{code}` | ウォッチリスト |
| GET/POST | `/trades`, PATCH `/trades/{id}/close`, DELETE `/trades/{id}` | 取引記録 |
| GET | `/portfolio/summary` | 資金・損益・勝率・本日の損益・資金管理の状態 |
| GET | `/notifications`, POST `/notifications/read` | 通知 |
| GET | `/push/public-key`, POST `/push/subscribe`, POST `/push/test` | Web Push |
| POST | `/scan` | シグナル走査を今すぐ実行 |
| POST | `/backtest`, GET `/backtest/{id}`, GET `/backtest` | バックテスト |
| POST | `/reviews`, GET `/reviews`, POST `/reviews/proposals/{id}/approve\|reject` | AI反省会 |
| WS | `/ws/stream` | 指数・通知のリアルタイム配信 |

エラーは `{"detail": "日本語のメッセージ"}` で返す。外部 API の失敗はデータ状態「エラー」として返し、古い値を最新として表示しない。

## 5. ディレクトリ構成

```
ai-trade-japan/
├ docs/DESIGN.md
├ backend/
│  ├ app/
│  │  ├ main.py  config.py  schemas.py  security.py
│  │  ├ api/        health, market, stocks, screening, analysis, settings, watchlist,
│  │  │             trades, portfolio, notifications, push, scan, backtest, reviews, ws
│  │  ├ core/       indicators, timeframes, features, scoring, screening, planner,
│  │  │             risk, costs, backtest, review
│  │  ├ data/       market (時間・呼値), universe, providers/{base,sample,jquants,registry}
│  │  ├ ai/         llm, prompts, validate, templates
│  │  ├ db/         models, session, repo
│  │  └ services/   signals, notifications, push, realtime, scheduler
│  ├ scripts/gen_supabase_sql.py
│  └ tests/
├ frontend/
│  ├ app/        (home) screening analysis/[code] watchlist portfolio settings backtest notifications
│  ├ components/ BottomNav, Header, DataStatusBadge, ModeSwitch, CandidateCard, PriceChart, ...
│  ├ lib/        api.ts types.ts format.ts validate.ts
│  ├ public/     manifest.webmanifest sw.js icons
│  └ tests/      (vitest + Playwright)
└ supabase/migrations/0001_init.sql
```

## 6. 実装工程

| STEP | 内容 |
|---|---|
| 1 | 設計（本書） |
| 2 | UI（5タブ・ヘッダー・プレミアムダーク・PWA） |
| 3 | DB（モデル・Supabase SQL） |
| 4 | サンプルデータ・チャート・分析表示 |
| 5 | 株価 API 連携（プロバイダ切替・データ状態・J-Quants 実装） |
| 6 | AI 銘柄選定・AI 売買分析（スコア・計画・LLM 解説と検証） |
| 7 | 通知・資金管理 |
| 8 | バックテスト・AI反省会 |
| 9 | 全体検証（単体テスト・画面テスト・手動確認） |

## 計算の決まり（要点）

### 時間足
15分足でトレンド、5分足と1分足でエントリーを判定。日足は SMA75 等の長期確認に使う。

### AI スコア（100点）
| 項目 | 配点 | 内容 |
|---|---|---|
| トレンド・移動平均 | 20 | 15分足 SMA5/25/75 の並びと SMA25 の傾き、日足の位置 |
| VWAP | 20 | 価格と VWAP の位置関係・乖離（ATR 比）・直近の上抜け/下抜け |
| 出来高・売買代金 | 20 | 出来高倍率（5分足出来高 / 過去平均）と売買代金 |
| RSI・MACD | 15 | RSI14 の水準と変化（過熱は減点）、MACD ヒストグラムの向き |
| ブレイクアウト・押し目 | 15 | 高値/安値更新、押し目買い・戻り売りの形 |
| 流動性・スプレッド | 10 | 売買代金と呼値比スプレッド |

買い方向・売り方向の両方を計算し、高い方を採用。売りは **貸借銘柄（空売り可）** の場合のみ候補にする。

### モード
- 慎重：VWAP とトレンドの一致、出来高の裏付け（倍率 1.2 以上）、移動平均の向き一致、MACD 同方向、RSI 非過熱（買い 70 以下 / 売り 30 以上）、流動性、R:R 1:1.5 以上をすべて満たすこと。85 以上「強い候補」、75〜84「候補」、74 以下「様子見」。
- 積極：ブレイクアウト・VWAP 突破・出来高急増・押し目買い・戻り売り・トレンド転換・勢いの変化のいずれかが出ていること。80 以上「強い候補」、65〜79「候補」、64 以下「様子見」。流動性・R:R・資金管理の条件は緩めない。

### 売買計画
- エントリー：現在値 ± 0.1×ATR（5分足）を呼値に丸める。
- 損切：直近12本（5分足）の安値（売りは高値）の1呼値外。距離は 0.5〜1.5×ATR に制限。
- 利確：リスク幅の 2 倍。途中に抵抗線（当日高値・前日高値など。売りは支持線）があり 1.5 倍以上確保できるならその手前。1.5 倍未満なら「様子見」。
- 株数：1 回の最大損失（資金 × 0.5%）÷（1株あたり損失 + スリッページ + 手数料）を 100 株単位で切り捨て。必要資金が資金を超える場合は減らす。100 株未満なら「様子見」。
- 資金管理：1日の損失 1.5% 到達、保有 3 件、3 連敗 のいずれかで新規候補を停止（設定で変更可）。

### AI（LLM）の役割
スコア・価格・株数はすべてプログラムが計算する。LLM は計算結果の説明だけを書く。
出力は JSON スキーマで受け取り、(1) 形式、(2) 文中の数値が入力値に含まれるか、(3) 売買方向の矛盾、(4) 断定的な表現（「必ず」「確実」等）を検証し、不合格ならテンプレート文を表示する（画面に「テンプレート」と表示）。

### バックテスト
各5分足の確定時点までのデータだけで判定（先読みなし）、次の足の始値＋スリッページで約定、以降の1分足で利確/損切を判定（同じ足で両方に触れたら損切を優先）、15:25 に強制決済。手数料・スリッページを差し引く。
