"""無料の公式 API（FRED・e-Stat・EDINET）から研究用データを取得して DB に保存する。

使い方（backend で。キーは環境変数で渡す。キーをコマンドラインや画面に出さない）:
  FRED_API_KEY=... ESTAT_APP_ID=... ESTAT_TABLES=... EDINET_API_KEY=... python -m scripts.fetch_free_data
キーのない提供元は取得せず「未取得」と表示する。
"""
from __future__ import annotations

import argparse
from datetime import date

from app.config import Config
from app.data.universe import SAMPLE_UNIVERSE
from app.db.session import Database
from app.research.sources import fetch_all


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2015-01-01", help="経済指標の取得開始日")
    ap.add_argument("--edinet-days", type=int, default=30, help="EDINET の提出書類一覧を確認する日数")
    ap.add_argument("--codes", default="", help="EDINET で対象にする銘柄コード（カンマ区切り。省略時はサンプルの銘柄一覧）")
    a = ap.parse_args()
    cfg = Config()
    db = Database(cfg.database_url)
    db.create_all()
    codes = set(filter(None, a.codes.split(","))) or {s.code for s in SAMPLE_UNIVERSE}
    with db.SessionLocal() as s:
        for r in fetch_all(s, codes, date.fromisoformat(a.start), date.today(), a.edinet_days):
            print(f"[{r.source}] {r.status}: {r.message}（新規保存 {r.saved}件）")
            for k, v in r.details.items():
                print(f"    {k}: {v}")


if __name__ == "__main__":
    main()
