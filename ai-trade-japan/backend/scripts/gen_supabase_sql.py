"""SQLAlchemy のモデルから Supabase（PostgreSQL）用の SQL を作る。
使い方:
  python -m scripts.gen_supabase_sql > ../supabase/migrations/0001_init.sql        # 全テーブル
  python -m scripts.gen_supabase_sql 0002 data_refresh_runs ... > ../supabase/migrations/0002_xxx.sql
                                                                                  # 指定したテーブルだけ
"""
import sys

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db.models import Base

args = sys.argv[1:]
only = set(args[1:]) if args else None
if only:
    unknown = only - set(Base.metadata.tables)
    if unknown:
        sys.exit(f"不明なテーブル: {', '.join(sorted(unknown))}")
    print(f"-- AI TRADE JAPAN 追加スキーマ {args[0]}（backend/scripts/gen_supabase_sql.py で生成）")
else:
    print("-- AI TRADE JAPAN 初期スキーマ（backend/scripts/gen_supabase_sql.py で生成）")
print("-- バックエンドのみが接続する想定のため、RLS を有効にして匿名キーからは読み書きできないようにする。\n")
for table in Base.metadata.sorted_tables:
    if only and table.name not in only:
        continue
    print(str(CreateTable(table).compile(dialect=postgresql.dialect())).strip() + ";\n")
    for idx in table.indexes:
        print(str(CreateIndex(idx).compile(dialect=postgresql.dialect())).strip() + ";")
    print(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY;\n")
