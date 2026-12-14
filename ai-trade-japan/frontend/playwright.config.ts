import os from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// e2e 専用の空のデータベースと固定時刻（2026-12-08 10:45 のザラ場）でバックエンドを起動する。
// 事前に `npm run build` が必要。
const db = path.join(os.tmpdir(), `atj-e2e-${process.pid}.db`);
const keys = path.join(os.tmpdir(), `atj-e2e-keys-${process.pid}.json`);
const backendEnv = [
  `DATABASE_URL=sqlite:///${db}`,
  `FREE_KEYS_FILE=${keys}`,
  "DATA_SOURCES=sample",
  "FIXED_NOW=2026-12-08T10:45:00+09:00",
  "SCHEDULER_ENABLED=0",
  "LLM_ENABLED=0",
].join(" ");

export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: { ...devices["Pixel 7"], baseURL: "http://localhost:3000", trace: "off" },
  webServer: [
    {
      command: `cd ../backend && rm -f ${db} ${keys} && env ${backendEnv} .venv/bin/uvicorn app.asgi:app --port 8000`,
      url: "http://localhost:8000/api/health",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npm run start",
      url: "http://localhost:3000",
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
