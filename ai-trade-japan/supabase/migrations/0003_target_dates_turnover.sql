-- AI TRADE JAPAN 追加スキーマ 0003（手書き。backend/app/db/models.py と同じ変更）
-- データの対象日を取得日時（fetched_at）とは別に保存する。分足の売買代金（J-Quants の Va）を保存する。

ALTER TABLE stock_data_status ADD COLUMN IF NOT EXISTS daily_target_date DATE;
ALTER TABLE stock_data_status ADD COLUMN IF NOT EXISTS minute_target_date DATE;
ALTER TABLE price_bars ADD COLUMN IF NOT EXISTS va FLOAT;
