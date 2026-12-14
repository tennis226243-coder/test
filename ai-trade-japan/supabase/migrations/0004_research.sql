-- AI TRADE JAPAN 追加スキーマ 0004（gen_supabase_sql.py で生成し、IF NOT EXISTS を付けて再実行可能にした）
-- バックエンドのみが接続する想定のため、RLS を有効にして匿名キーからは読み書きできないようにする。

CREATE TABLE IF NOT EXISTS company_fundamentals (
	id SERIAL NOT NULL, 
	code VARCHAR(10) NOT NULL, 
	period VARCHAR(20) NOT NULL, 
	disclosed_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	metrics JSON NOT NULL, 
	source VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_fundamental UNIQUE (code, period, disclosed_at)
);

CREATE INDEX IF NOT EXISTS ix_company_fundamentals_code ON company_fundamentals (code);
ALTER TABLE company_fundamentals ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS econ_observations (
	id SERIAL NOT NULL, 
	series VARCHAR(40) NOT NULL, 
	period VARCHAR(20) NOT NULL, 
	revision INTEGER NOT NULL, 
	value FLOAT NOT NULL, 
	released_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	source VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_econ_obs UNIQUE (series, period, revision)
);

CREATE INDEX IF NOT EXISTS ix_econ_observations_series ON econ_observations (series);
ALTER TABLE econ_observations ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS news_items (
	id SERIAL NOT NULL, 
	dedupe_key VARCHAR(64) NOT NULL, 
	code VARCHAR(10), 
	title TEXT NOT NULL, 
	body TEXT NOT NULL, 
	url TEXT NOT NULL, 
	source VARCHAR(40) NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	sentiment VARCHAR(12), 
	importance INTEGER, 
	duration VARCHAR(12), 
	classified_by VARCHAR(40), 
	PRIMARY KEY (id), 
	UNIQUE (dedupe_key)
);

CREATE INDEX IF NOT EXISTS ix_news_items_published_at ON news_items (published_at);
CREATE INDEX IF NOT EXISTS ix_news_items_code ON news_items (code);
ALTER TABLE news_items ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS regional_exposures (
	id SERIAL NOT NULL, 
	code VARCHAR(10) NOT NULL, 
	region VARCHAR(20) NOT NULL, 
	weight FLOAT NOT NULL, 
	as_of DATE NOT NULL, 
	source VARCHAR(80) NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_regional_exposure UNIQUE (code, region, as_of)
);

CREATE INDEX IF NOT EXISTS ix_regional_exposures_code ON regional_exposures (code);
ALTER TABLE regional_exposures ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS research_runs (
	id SERIAL NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	params JSON NOT NULL, 
	report JSON, 
	proposal JSON, 
	approval VARCHAR(10) NOT NULL, 
	decided_at TIMESTAMP WITH TIME ZONE, 
	error TEXT, 
	PRIMARY KEY (id)
);

ALTER TABLE research_runs ENABLE ROW LEVEL SECURITY;

