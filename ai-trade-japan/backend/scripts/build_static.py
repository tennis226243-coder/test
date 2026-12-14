"""閲覧専用版（GitHub Pages）のデータを作る。GitHub Actions で実行する。

1. 設定（環境変数）の提供元から株価データを更新し、AI 銘柄選定・分析を計算する（いつもの「株価データ更新」と同じ処理）
2. 画面が読む API の応答を、そのまま JSON ファイルに保存する（ファイル名の規則は frontend/lib/api.ts の staticKey と同じ）
3. 作成日時・データの種類を meta.json に、銘柄コードの一覧を codes.json に書く

使い方（backend で）：
  DATA_SOURCES=sample python -m scripts.build_static --out ../frontend/public/data
エラーになった API も、メッセージ（__status と detail）を保存する。取得できなかった値を推測で埋めない。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.parse import parse_qsl

os.environ.setdefault("SCHEDULER_ENABLED", "0")
os.environ.setdefault("RESEARCH_SYNC_TRAINING", "1")  # AI総合予測のモデルを、保存する前に学習させる
os.environ.setdefault("RATE_LIMIT_PER_MIN", "1000000")  # まとめて読むため、アプリの回数制限を外す（外部の提供元の制限は別）
os.environ.setdefault("LLM_ENABLED", "0")  # AI の文章（LLM）は使わない（閲覧専用版にはキーを置かない）

GLOBAL_PATHS = [
    "/status", "/settings", "/data/status", "/health", "/market/overview", "/portfolio/summary", "/reviews",
    "/screening", "/trades", "/watchlist", "/notifications?limit=100", "/backtest?kind=sample", "/backtest?kind=real",
    "/research/runs", "/research/catalog", "/import/summary", "/bridge/status", "/free-data", "/stocks?q=",
]
TFS = ("1m", "3m", "5m", "15m", "30m", "1d")
STEPS = (3, 6, 12)


def static_key(path: str) -> str:
    """frontend/lib/api.ts の staticKey と同じ規則。"""
    p, _, q = path.partition("?")
    pairs = sorted((k, v) for k, v in parse_qsl(q, keep_blank_values=True) if k != "v")
    base = re.sub(r"/+", "__", p.strip("/")) or "index"
    tail = "_".join(f"{k}-{v}" for k, v in pairs)
    key = f"{base}--{tail}" if tail else base
    return re.sub(r"[^A-Za-z0-9_\-.]", lambda m: "~" + format(ord(m.group(0)), "x"), key)


def stock_paths(code: str) -> list[str]:
    return ([f"/analysis/{code}", f"/stocks/{code}/ai-forecast", f"/stocks/{code}/links"]
            + [f"/stocks/{code}/bars?tf={tf}" for tf in TFS]
            + [f"/stocks/{code}/forecast?steps={s}" for s in STEPS])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="JSON の出力先（frontend/public/data）")
    a = ap.parse_args()

    from fastapi.testclient import TestClient

    from app.config import Config
    from app.data.providers.registry import make_sources
    from app.db.session import Database
    from app.main import create_app
    from app.services.context import AppContext
    from app.services.refresh import start_refresh

    tmp = Path(tempfile.mkdtemp(prefix="atj-static-"))
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/static.db"
    os.environ["FREE_KEYS_FILE"] = str(tmp / "free_keys.json")
    cfg = Config()
    db = Database(cfg.database_url)
    db.create_all()
    ctx = AppContext(cfg, db, make_sources(cfg))
    now = ctx.now()
    summary = start_refresh(ctx, "auto", now, background=False)
    print(f"株価データ更新：{summary.get('status')} {summary.get('message')}")

    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    codes = sorted(ctx.store.stocks)
    paths = GLOBAL_PATHS + [p for c in codes for p in stock_paths(c)]
    ok = err = 0
    with TestClient(create_app(ctx)) as client:
        for p in paths:
            r = client.get(f"/api{p}")
            try:
                body = r.json()
            except ValueError:
                body = None
            if r.status_code == 200 and body is not None:
                ok += 1
            else:
                err += 1
                detail = body.get("detail") if isinstance(body, dict) else None
                body = {"__status": r.status_code, "detail": detail or f"データを作れませんでした（{r.status_code}）"}
            key = "stocks" if p == "/stocks?q=" else static_key(p)  # 銘柄検索は画面側で絞り込む
            (out / f"{key}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    meta = {"generated_at": ctx.now().isoformat(), "sources": [s.label for s in ctx.sources], "sample": ctx.is_sample,
            "refresh": {"status": summary.get("status"), "message": summary.get("message")}}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (out / "codes.json").write_text(json.dumps(codes), encoding="utf-8")
    print(f"保存：{ok}件（エラーの応答 {err}件）・銘柄 {len(codes)}・出力先 {out}")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
