-- AI TRADE JAPAN 追加スキーマ 0002（backend/scripts/gen_supabase_sql.py で生成）
-- バックエンドのみが接続する想定のため、RLS を有効にして匿名キーからは読み書きできないようにする。

CREATE TABLE data_refresh_runs (
	id SERIAL NOT NULL, 
	trigger VARCHAR(10) NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	summary JSON, 
	message TEXT NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_data_refresh_runs_started_at ON data_refresh_runs (started_at);
ALTER TABLE data_refresh_runs ENABLE ROW LEVEL SECURITY;

CREATE TABLE job_locks (
	name VARCHAR(50) NOT NULL, 
	owner VARCHAR(64) NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (name)
);

ALTER TABLE job_locks ENABLE ROW LEVEL SECURITY;

CREATE TABLE llm_usage (
	id SERIAL NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	purpose VARCHAR(20) NOT NULL, 
	model VARCHAR(80) NOT NULL, 
	input_tokens INTEGER NOT NULL, 
	output_tokens INTEGER NOT NULL, 
	ok BOOLEAN NOT NULL, 
	error VARCHAR(50), 
	latency_ms INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_llm_usage_created_at ON llm_usage (created_at);
ALTER TABLE llm_usage ENABLE ROW LEVEL SECURITY;

CREATE TABLE price_bars (
	id SERIAL NOT NULL, 
	code VARCHAR(10) NOT NULL, 
	tf VARCHAR(4) NOT NULL, 
	t TIMESTAMP WITH TIME ZONE NOT NULL, 
	o FLOAT NOT NULL, 
	h FLOAT NOT NULL, 
	l FLOAT NOT NULL, 
	c FLOAT NOT NULL, 
	v FLOAT NOT NULL, 
	source VARCHAR(20) NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_price_bar UNIQUE (code, tf, t)
);

ALTER TABLE price_bars ENABLE ROW LEVEL SECURITY;

CREATE TABLE stock_data_status (
	code VARCHAR(10) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	market VARCHAR(20) NOT NULL, 
	shortable BOOLEAN NOT NULL, 
	topix100 BOOLEAN NOT NULL, 
	source VARCHAR(20) NOT NULL, 
	source_label VARCHAR(100) NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	delay_sec INTEGER NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	from_previous BOOLEAN NOT NULL, 
	error TEXT, 
	issues JSON NOT NULL, 
	sources_tried JSON NOT NULL, 
	run_id INTEGER, 
	PRIMARY KEY (code), 
	FOREIGN KEY(run_id) REFERENCES data_refresh_runs (id) ON DELETE SET NULL
);

ALTER TABLE stock_data_status ENABLE ROW LEVEL SECURITY;

