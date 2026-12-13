# AI TRADE JAPAN

A personal smartphone web app (PWA) that supports day trading in Japanese stocks (TSE Prime, Standard and Growth).
**It does not place orders.** You place orders in your broker's app and record the results here.

- Frontend: Next.js 15 / TypeScript / Tailwind CSS / Lightweight Charts (`frontend/`)
- Backend: FastAPI / SQLAlchemy / NumPy (`backend/`)
- DB: SQLite for development; Supabase (PostgreSQL) in production (`supabase/migrations/0001_init.sql`, `0002_market_data.sql`)
- AI explanations: Claude API (optional; when unset it falls back to template text)
- Notifications: in-app notification list, WebSocket and Web Push (Web Push needs VAPID keys)

The design document is `docs/DESIGN.md`. The market data provider survey (terms, latency, limits) is `docs/DATA_SOURCES.md`.

> ⚠️ Out of the box it runs on **sample data (synthetic data, not real prices)**.
> Screening and backtest results on sample data have no investment value.
> The app starts with **no price data**: press 「株価データ更新」 (Refresh price data) on the home or AI銘柄選定 screen,
> or turn on automatic refresh in Settings. Each refresh fetches from every configured provider, validates the data,
> stores only valid bars, recomputes indicators and reruns the AI screening. If data is stale, failed or inconsistent,
> no new candidates are produced.
> To get the price of a single stock, enter its code on the AI売買分析 screen and press 「この銘柄の株価を取得」.
> Only that stock is fetched and validated; the result always shows the data kind (sample / delayed / daily close) and its time.

## Setup (development)

### Backend

```bash
cd backend
python3 -m venv .venv            # or: uv venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.asgi:app --port 8000
# Tests
.venv/bin/python -m pytest -q
# Same tests on PostgreSQL (each test recreates all tables in that database)
TEST_DATABASE_URL=postgresql://user@host/dbname .venv/bin/python -m pytest -q
```

The `FIXED_NOW=2026-12-08T10:45:00+09:00` setting fixes the current time, so you can check the trading-hours screens outside market hours.

### Frontend

```bash
cd frontend
npm ci
cp .env.local.example .env.local
npm run dev                      # http://localhost:3000
npm run lint                     # Type check
npm test                         # Unit tests (vitest)
npm run build && npm run e2e     # e2e (Playwright; starts the backend with a dedicated DB)
```

`BACKEND_URL` is baked in at build time (the Next.js `/api` → backend forwarding).

## Environment variables (backend)

| Name | Description | Default |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/app.db` or `postgresql+psycopg://...` (Supabase) | SQLite |
| `DATA_SOURCES` | Data providers in priority order (comma-separated): `sample`, `jquants`, `rss` (MARKETSPEED II RSS relayed from your PC), `csv` (CSV files you import in the app) (`public` = links only). Sample data cannot be mixed with real providers | `sample` |
| `JQUANTS_API_KEY` | J-Quants API V2 key (`x-api-key`; backend only, never logged) | none |
| `JQUANTS_PLAN` / `JQUANTS_MINUTE_ADDON` | `free` / `light` / `standard` / `premium` and whether the minute-bar add-on is contracted (`1`/`true` or `0`/`false`) | `free` / `false` |
| `UNIVERSE_CODES` | Stock codes fetched on each refresh (comma-separated) | 27 large-cap codes |
| `REFRESH_TIMEOUT_SEC` | Upper limit for one refresh | `300` |
| `RATE_LIMIT_PER_MIN` | API requests per minute per client IP | `300` |
| `ANTHROPIC_API_KEY` | Claude API key (backend only; never exposed to the frontend) | none (template text) |
| `LLM_MODEL` / `LLM_ENABLED` | Model name / `0` disables it | `claude-opus-5-5` / `1` |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` | Web Push keys | none (no push) |
| `APP_ACCESS_TOKEN` | Passphrase for write operations (always set it in production) | none |
| `CORS_ORIGINS` | Allowed origins (comma-separated) | `http://localhost:3000` |
| `SCHEDULER_ENABLED` | Automatic refresh loop (interval is set in the app, limited by the provider) / `0` stops it | `1` |
| `STALE_AFTER_SEC` | Seconds after which intraday data counts as stale (no new candidates) | `180` |
| `FRED_API_KEY` / `ESTAT_APP_ID` / `EDINET_API_KEY` / `ESTAT_TABLES` | Free research data keys. They can also be pasted on the 「無料データの取得」 screen (Settings → 無料データの取得); keys saved there are stored only in `FREE_KEYS_FILE` on the backend (owner-only permissions) and are never returned to the browser. Environment variables take priority | none |
| `FREE_KEYS_FILE` | Where keys pasted in the app are stored | `./data/free_keys.json` |
| `FIXED_NOW` | Fixed current time for testing and demos | none |

Generate VAPID keys with, for example, `npx web-push generate-vapid-keys`.

## Steps that need a human (external contracts and credentials)

1. **Real-time intraday price data (required)**
   The app's decisions use 1-minute bars. J-Quants has no same-day intraday data: its minute bars (add-on) are updated once a day
   (around 16:30) and are shown as "日次更新の分足データ", for **past analysis and backtests only**, never as real-time data.
   Real-time use needs a contract with a market data API that has 1-minute bars or tick prices (such as a broker API or a paid data vendor),
   plus implementing `MarketDataProvider` in `backend/app/data/providers/` (the interface is in `base.py`).
   Check the license terms (personal use, display permission) yourself.
2. **J-Quants**: read the terms, choose a plan (and the minute-bar add-on if you want real-data backtests), issue an API key and set
   `DATA_SOURCES=jquants`, `JQUANTS_API_KEY`, `JQUANTS_PLAN`, `JQUANTS_MINUTE_ADDON`. **Real API calls are untested** (no API key in this
   environment; only mocked tests). J-Quants has no same-day intraday data and no Nikkei 225, so with J-Quants alone the app shows
   daily analysis only and produces no day-trade candidates. Data is "not updated" until the new target date has actually been fetched,
   even after 16:30. See `docs/DATA_SOURCES.md` (section 6).
3. **Claude API**: issue an API key in the Anthropic Console and set `ANTHROPIC_API_KEY` (usage is billed).
4. **Supabase**: create a project, apply `supabase/migrations/0001_init.sql`, `0002_market_data.sql`, `0003_target_dates_turnover.sql`, `0004_research.sql` and `0005_external_bars.sql` in order, and set `DATABASE_URL`.
   The app is single-user (one passphrase); per-user separation would need a schema and auth change and is a human decision.
   RLS is enabled with no policies (the backend connects directly as the service role).
5. **Web Push**: generate VAPID keys and set them. On iPhone, notifications work only after you add the app to the home screen.
6. **Hosting**: the frontend on Vercel or similar (set `BACKEND_URL`); the backend needs a resident process (Render, Fly.io, Cloud Run with min instances = 1, etc.)
   so the scheduler can keep running. Use HTTPS and always set `APP_ACCESS_TOKEN`.
7. **Research engine (multi-factor forecasting, `backend/app/research/`)**: separate from the existing trading logic.
   Only price data (sample in this environment) is used today. Macro (FRED / e-Stat / BOJ), news, company financials, margin data
   and regional exposure are **not obtained** and need contracts or API keys plus network permission; the tables and
   point-in-time readers are ready (`0004_research.sql`). Results on sample data are not real performance.
   A research result is used by the "AI総合予測" panel only after you approve it on the research page.
   See `docs/RESEARCH_PLAN.md` and `docs/RESEARCH_RESULTS.md`.

## Stock prices without an API

Settings → 「API を使わない株価の取得」 (`/import`):

- **CSV import (`csv`)**: import daily or 1-minute bars exported from your broker. Rows that are out of session, in the future, unfinished, duplicated or inconsistent are not saved, and the reason is shown. Imported data is treated as end-of-day data (never shown as real-time). For 1-minute files you must say whether the time is the bar's start or end.
- **MARKETSPEED II RSS relay (`rss`)**: `bridge/rss_bridge.py` runs on your Windows PC next to Excel (MARKETSPEED II RSS), reads the sheets every few seconds and posts the values to `/api/bridge/push`. The bar currently forming is not used; if the relay stops, data becomes stale and no new candidates are produced. Without `APP_ACCESS_TOKEN` the server accepts pushes only from the same machine. **Not tested on Windows/Excel in this environment** (only the parsing logic and the server side are tested). Check the RSS terms of use yourself (personal use, no redistribution).
- **Excel add-in (HTML/JavaScript, no Python)**: `/excel-addin` is an Office task-pane add-in that reads the same sheets with Office.js and posts to `/api/bridge/push` through the app's `/api` proxy. Download the manifest from `/excel-addin/manifest.xml` (generated for the URL the app is served from), put it in a shared-folder add-in catalog, and add it from Insert → My Add-ins. Excel add-ins require the app to be served over **HTTPS**, and pushes through the proxy always need `APP_ACCESS_TOKEN`. **Not tested in real Excel** (tested with a fake Office.js in Playwright).
- Pushes that arrive through the frontend proxy (they look like `127.0.0.1` to the backend) are never treated as same-machine pushes.
- Websites are never scraped.
- Supabase: apply `supabase/migrations/0005_external_bars.sql`.

## Security

- API keys are read from backend environment variables only; the browser goes through `/api` on the same origin.
- Write APIs require the `APP_ACCESS_TOKEN` passphrase (constant-time comparison).
- AI output is checked server-side for schema, invented numbers, forbidden phrases and direction mismatches, and the frontend checks its shape again before displaying it. If either check fails, template text is shown.
- Security headers (nosniff, frame denial, etc.) are set on both the backend and the frontend.
- Write requests from an `Origin` not in `CORS_ORIGINS` are rejected (403); requests are rate limited per client IP (429).
- Provider access is rate limited below each provider's published limit; a 429 from the provider stops that provider for the refresh.
- Public sites (Yahoo!ファイナンス, 株探, 日経) are shown as links only. Nothing is scraped.
