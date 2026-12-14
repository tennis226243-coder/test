#!/usr/bin/env bash
# AI TRADE JAPAN の閲覧専用版（GitHub Pages）を作る。GitHub Actions から呼ぶ。
#   bash ai-trade-japan/scripts/build-pages.sh <出力先> <公開先のパス>
#   例: bash ai-trade-japan/scripts/build-pages.sh _site/ai-trade /test/ai-trade
# 株価データの提供元は環境変数 DATA_SOURCES（既定 sample）。J-Quants を使う場合は JQUANTS_API_KEY を
# リポジトリの Secrets に登録し、DATA_SOURCES=jquants を Variables（ATJ_DATA_SOURCES）に設定する。
set -euo pipefail
OUT="$(realpath -m "$1")"
BASE="$2"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

cd "$ROOT/backend"
python -m pip install --quiet -r requirements.txt
DATA_SOURCES="${DATA_SOURCES:-sample}" python -m scripts.build_static --out "$ROOT/frontend/public/data"

cd "$ROOT/frontend"
npm ci --no-audit --no-fund
node scripts/build-static.mjs "$BASE"

rm -rf "$OUT"
mkdir -p "$OUT"
cp -r out/. "$OUT/"
echo "AI TRADE JAPAN（閲覧専用版）を $OUT に書き出しました"
