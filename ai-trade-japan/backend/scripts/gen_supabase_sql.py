"""SQLAlchemy のモデルから Supabase（PostgreSQL）用の SQL を作る。
使い方: python -m scripts.gen_supabase_sql > ../supabase/migrations/0001_init.sql
"""
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from app.db.models import Base

print("-- AI TRADE JAPAN 初期スキーマ（backend/scripts/gen_supabase_sql.py で生成）")
print("-- バックエンドのみが接続する想定のため、RLS を有効にして匿名キーからは読み書きできないようにする。\n")
for table in Base.metadata.sorted_tables:
    print(str(CreateTable(table).compile(dialect=postgresql.dialect())).strip() + ";\n")
    for idx in table.indexes:
        print(str(CreateIndex(idx).compile(dialect=postgresql.dialect())).strip() + ";")
    print(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY;\n")
