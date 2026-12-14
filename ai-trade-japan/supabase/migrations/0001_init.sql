-- AI TRADE JAPAN 初期スキーマ（backend/scripts/gen_supabase_sql.py で生成）
-- バックエンドのみが接続する想定のため、RLS を有効にして匿名キーからは読み書きできないようにする。

CREATE TABLE ai_explanations (
	id SERIAL NOT NULL, 
	cache_key VARCHAR(100) NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	content JSON NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (cache_key)
);

ALTER TABLE ai_explanations ENABLE ROW LEVEL SECURITY;

CREATE TABLE app_settings (
	id SERIAL NOT NULL, 
	data JSON NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

ALTER TABLE app_settings ENABLE ROW LEVEL SECURITY;

CREATE TABLE backtest_runs (
	id SERIAL NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	params JSON NOT NULL, 
	metrics JSON, 
	result JSON, 
	error TEXT, 
	PRIMARY KEY (id)
);

ALTER TABLE backtest_runs ENABLE ROW LEVEL SECURITY;

CREATE TABLE notifications (
	id SERIAL NOT NULL, 
	dedupe_key VARCHAR(200) NOT NULL, 
	type VARCHAR(30) NOT NULL, 
	code VARCHAR(10), 
	title VARCHAR(200) NOT NULL, 
	body TEXT NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	read BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (dedupe_key)
);

CREATE INDEX ix_notifications_created_at ON notifications (created_at);
ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;

CREATE TABLE push_subscriptions (
	id SERIAL NOT NULL, 
	endpoint VARCHAR(1000) NOT NULL, 
	p256dh VARCHAR(200) NOT NULL, 
	auth VARCHAR(100) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (endpoint)
);

ALTER TABLE push_subscriptions ENABLE ROW LEVEL SECURITY;

CREATE TABLE reviews (
	id SERIAL NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	period_from VARCHAR(10), 
	period_to VARCHAR(10), 
	stats JSON NOT NULL, 
	narrative TEXT NOT NULL, 
	narrative_source VARCHAR(10) NOT NULL, 
	PRIMARY KEY (id)
);

ALTER TABLE reviews ENABLE ROW LEVEL SECURITY;

CREATE TABLE signals (
	id SERIAL NOT NULL, 
	trade_date VARCHAR(10) NOT NULL, 
	code VARCHAR(10) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	mode VARCHAR(12) NOT NULL, 
	direction VARCHAR(4) NOT NULL, 
	score INTEGER NOT NULL, 
	label VARCHAR(10) NOT NULL, 
	entry_low FLOAT NOT NULL, 
	entry_high FLOAT NOT NULL, 
	take_profit FLOAT NOT NULL, 
	stop_loss FLOAT NOT NULL, 
	shares INTEGER NOT NULL, 
	payload JSON NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_signal_day UNIQUE (trade_date, code, mode, direction)
);

CREATE INDEX ix_signals_code ON signals (code);
CREATE INDEX ix_signals_trade_date ON signals (trade_date);
ALTER TABLE signals ENABLE ROW LEVEL SECURITY;

CREATE TABLE watchlist_items (
	id SERIAL NOT NULL, 
	code VARCHAR(10) NOT NULL, 
	note VARCHAR(200) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (code)
);

ALTER TABLE watchlist_items ENABLE ROW LEVEL SECURITY;

CREATE TABLE review_proposals (
	id SERIAL NOT NULL, 
	review_id INTEGER NOT NULL, 
	key VARCHAR(50) NOT NULL, 
	current_value FLOAT NOT NULL, 
	proposed_value FLOAT NOT NULL, 
	reason TEXT NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	decided_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(review_id) REFERENCES reviews (id) ON DELETE CASCADE
);

CREATE INDEX ix_review_proposals_review_id ON review_proposals (review_id);
ALTER TABLE review_proposals ENABLE ROW LEVEL SECURITY;

CREATE TABLE trades (
	id SERIAL NOT NULL, 
	code VARCHAR(10) NOT NULL, 
	name VARCHAR(100) NOT NULL, 
	direction VARCHAR(4) NOT NULL, 
	mode VARCHAR(12) NOT NULL, 
	signal_id INTEGER, 
	entry_price FLOAT NOT NULL, 
	exit_price FLOAT, 
	shares INTEGER NOT NULL, 
	fee FLOAT NOT NULL, 
	opened_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	closed_at TIMESTAMP WITH TIME ZONE, 
	planned_entry_low FLOAT, 
	planned_entry_high FLOAT, 
	planned_tp FLOAT, 
	planned_sl FLOAT, 
	exit_reason VARCHAR(12), 
	pnl FLOAT, 
	triggers JSON NOT NULL, 
	score INTEGER, 
	note VARCHAR(500) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(signal_id) REFERENCES signals (id) ON DELETE SET NULL
);

CREATE INDEX ix_trades_code ON trades (code);
ALTER TABLE trades ENABLE ROW LEVEL SECURITY;

