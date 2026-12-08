# AI TRADE JAPAN

A personal smartphone web app (PWA) that supports day trading in Japanese stocks (TSE Prime, Standard and Growth).
**It does not place orders.** You place orders in your broker's app and record the results here.

- Frontend: Next.js 15 / TypeScript / Tailwind CSS / Lightweight Charts (`frontend/`)
- Backend: FastAPI / SQLAlchemy / NumPy (`backend/`)
- DB: SQLite for development; Supabase (PostgreSQL) in production (`supabase/migrations/0001_init.sql`)
- AI explanations: Claude API (optional; when unset it falls back to template text)
- Notifications: in-app notification list, WebSocket and Web Push (Web Push needs VAPID keys)

The design document is `docs/DESIGN.md`.

> ⚠️ Out of the box it runs on **sample data (synthetic data, not real prices)**.
> Screening and backtest results on sample data have no investment value.

## Setup (development)

### Backend

```bash
cd backend
python3 -m venv .venv            # or: uv venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.asgi:app --port 8000
# Tests
.venv/bin/python -m pytest -q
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
| `DATA_PROVIDER` | `sample` / `jquants` | `sample` |
| `JQUANTS_REFRESH_TOKEN` | J-Quants refresh token | none |
| `ANTHROPIC_API_KEY` | Claude API key (backend only; never exposed to the frontend) | none (template text) |
| `LLM_MODEL` / `LLM_ENABLED` | Model name / `0` disables it | `claude-opus-5-5` / `1` |
| `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` | Web Push keys | none (no push) |
| `APP_ACCESS_TOKEN` | Passphrase for write operations (always set it in production) | none |
| `CORS_ORIGINS` | Allowed origins (comma-separated) | `http://localhost:3000` |
| `SCAN_INTERVAL_SEC` / `SCHEDULER_ENABLED` | Automatic scan interval during trading hours / `0` stops it | `60` / `1` |
| `STALE_AFTER_SEC` | Seconds before data counts as "delayed" | `180` |
| `FIXED_NOW` | Fixed current time for testing and demos | none |

Generate VAPID keys with, for example, `npx web-push generate-vapid-keys`.

## Steps that need a human (external contracts and credentials)

1. **Real-time intraday price data (required)**
   The app's decisions use 1-minute bars. J-Quants only provides daily bars, so it can be used **for daily data and backtests only**.
   Real-time use needs a contract with a market data API that has 1-minute bars or tick prices (such as a broker API or a paid data vendor),
   plus implementing `MarketDataProvider` in `backend/app/data/providers/` (the interface is in `base.py`).
   Check the license terms (personal use, display permission) yourself.
2. **J-Quants**: register, get a refresh token and set `JQUANTS_REFRESH_TOKEN`. It could not be tested in this environment (no outbound connection).
   J-Quants does not provide the Nikkei 225, so the index display needs a separate source.
3. **Claude API**: issue an API key in the Anthropic Console and set `ANTHROPIC_API_KEY` (usage is billed).
4. **Supabase**: create a project, apply `supabase/migrations/0001_init.sql` and set `DATABASE_URL`.
   RLS is enabled with no policies (the backend connects directly as the service role).
5. **Web Push**: generate VAPID keys and set them. On iPhone, notifications work only after you add the app to the home screen.
6. **Hosting**: the frontend on Vercel or similar (set `BACKEND_URL`); the backend needs a resident process (Render, Fly.io, Cloud Run with min instances = 1, etc.)
   so the scheduler can keep running. Use HTTPS and always set `APP_ACCESS_TOKEN`.

## Security

- API keys are read from backend environment variables only; the browser goes through `/api` on the same origin.
- Write APIs require the `APP_ACCESS_TOKEN` passphrase (constant-time comparison).
- AI output is checked server-side for schema, invented numbers, forbidden phrases and direction mismatches, and the frontend checks its shape again before displaying it. If either check fails, template text is shown.
- Security headers (nosniff, frame denial, etc.) are set on both the backend and the frontend.
