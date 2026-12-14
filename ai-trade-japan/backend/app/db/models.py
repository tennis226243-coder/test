"""データベースのテーブル定義（SQLite / PostgreSQL 共通）。"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class AppSettings(Base):
    __tablename__ = "app_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Signal(Base):
    __tablename__ = "signals"
    __table_args__ = (UniqueConstraint("trade_date", "code", "mode", "direction", name="uq_signal_day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_date: Mapped[str] = mapped_column(String(10), index=True)
    code: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(100))
    mode: Mapped[str] = mapped_column(String(12))
    direction: Mapped[str] = mapped_column(String(4))
    score: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(10))
    entry_low: Mapped[float] = mapped_column(Float)
    entry_high: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float] = mapped_column(Float)
    shares: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="active")  # active / entered / invalidated / tp / sl
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Trade(Base):
    __tablename__ = "trades"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(100))
    direction: Mapped[str] = mapped_column(String(4))
    mode: Mapped[str] = mapped_column(String(12))
    signal_id: Mapped[int | None] = mapped_column(ForeignKey("signals.id", ondelete="SET NULL"), nullable=True)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    shares: Mapped[int] = mapped_column(Integer)
    fee: Mapped[float] = mapped_column(Float, default=0)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    planned_entry_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    planned_entry_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    planned_tp: Mapped[float | None] = mapped_column(Float, nullable=True)
    planned_sl: Mapped[float | None] = mapped_column(Float, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(12), nullable=True)
    pnl: Mapped[float | None] = mapped_column(Float, nullable=True)
    triggers: Mapped[list] = mapped_column(JSON, default=list)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(String(500), default="")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    type: Mapped[str] = mapped_column(String(30))
    code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    period_from: Mapped[str | None] = mapped_column(String(10), nullable=True)
    period_to: Mapped[str | None] = mapped_column(String(10), nullable=True)
    stats: Mapped[dict] = mapped_column(JSON)
    narrative: Mapped[str] = mapped_column(Text)
    narrative_source: Mapped[str] = mapped_column(String(10))  # llm / template


class ReviewProposal(Base):
    __tablename__ = "review_proposals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("reviews.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(50))
    current_value: Mapped[float] = mapped_column(Float)
    proposed_value: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending / approved / rejected
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BacktestRun(Base):
    __tablename__ = "backtest_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(10), default="running")  # running / done / error
    params: Mapped[dict] = mapped_column(JSON)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AiExplanation(Base):
    __tablename__ = "ai_explanations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cache_key: Mapped[str] = mapped_column(String(100), unique=True)
    source: Mapped[str] = mapped_column(String(10))
    content: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DataRefreshRun(Base):
    """「株価データ更新」1回分の記録。"""
    __tablename__ = "data_refresh_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger: Mapped[str] = mapped_column(String(10))  # manual / auto
    status: Mapped[str] = mapped_column(String(10), default="running")  # running / done / partial / error
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")


class StockDataStatus(Base):
    """銘柄ごとの最新の取得状態（採用した提供元・検査結果）。"""
    __tablename__ = "stock_data_status"
    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    market: Mapped[str] = mapped_column(String(20))
    shortable: Mapped[bool] = mapped_column(Boolean, default=False)
    topix100: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20))
    source_label: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(10))
    delay_sec: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(12))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    from_previous: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    issues: Mapped[list] = mapped_column(JSON, default=list)
    sources_tried: Mapped[list] = mapped_column(JSON, default=list)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("data_refresh_runs.id", ondelete="SET NULL"), nullable=True)
    # データの対象日（取得日時 fetched_at とは別に保存する）
    daily_target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    minute_target_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class PriceBar(Base):
    """検査を通った株価の足（採用した提供元のもの）。code は銘柄コードまたは指数コード。"""
    __tablename__ = "price_bars"
    # 一意制約が (code, tf, t) の索引を兼ねる（銘柄・足の種類ごとの期間検索に使う）
    __table_args__ = (UniqueConstraint("code", "tf", "t", name="uq_price_bar"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10))
    tf: Mapped[str] = mapped_column(String(4))  # 1m / 1d
    t: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    o: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    l: Mapped[float] = mapped_column(Float)
    c: Mapped[float] = mapped_column(Float)
    v: Mapped[float] = mapped_column(Float)
    va: Mapped[float | None] = mapped_column(Float, nullable=True)  # 売買代金（円）。提供元が出す場合のみ
    source: Mapped[str] = mapped_column(String(20))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class JobLock(Base):
    """二重実行を防ぐためのロック（複数のサーバーでも有効）。"""
    __tablename__ = "job_locks"
    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LlmUsage(Base):
    """Claude API の使用量の記録（本文や API キーは保存しない）。"""
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # explain / review
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(String(50), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)


# ---- 研究用データ（時点管理）。発表日時と取得日時を分けて保存し、過去の予測には当時わかっていた値だけを使う ----
class EconObservation(Base):
    """経済指標の観測値。改定ごとに1行（revision 0 が初回発表値）。"""
    __tablename__ = "econ_observations"
    __table_args__ = (UniqueConstraint("series", "period", "revision", name="uq_econ_obs"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series: Mapped[str] = mapped_column(String(40), index=True)  # 例: JP_CPI, US_10Y
    period: Mapped[str] = mapped_column(String(20))  # 対象期間（例: 2026-10, 2026Q3, 2026-12-08）
    revision: Mapped[int] = mapped_column(Integer, default=0)
    value: Mapped[float] = mapped_column(Float)
    released_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 発表日時
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 取得日時
    source: Mapped[str] = mapped_column(String(40))


class CompanyFundamental(Base):
    """企業の財務・決算の値（開示ごとに1行）。"""
    __tablename__ = "company_fundamentals"
    __table_args__ = (UniqueConstraint("code", "period", "disclosed_at", name="uq_fundamental"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), index=True)
    period: Mapped[str] = mapped_column(String(20))
    disclosed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metrics: Mapped[dict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(40))


class NewsItem(Base):
    """ニュース。本文の重複は dedupe_key（正規化した見出し・本文のハッシュ）で除く。"""
    __tablename__ = "news_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    code: Mapped[str | None] = mapped_column(String(10), nullable=True, index=True)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(40))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # 分類（AI による文章分類。価格の計算には使わない）
    sentiment: Mapped[str | None] = mapped_column(String(12), nullable=True)  # positive/negative/neutral/uncertain
    importance: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1〜3
    duration: Mapped[str | None] = mapped_column(String(12), nullable=True)  # intraday/days/weeks/long
    classified_by: Mapped[str | None] = mapped_column(String(40), nullable=True)


class RegionalExposure(Base):
    """企業の地域別エクスポージャー（売上比率など）。出典のある値だけを保存する。"""
    __tablename__ = "regional_exposures"
    __table_args__ = (UniqueConstraint("code", "region", "as_of", name="uq_regional_exposure"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), index=True)
    region: Mapped[str] = mapped_column(String(20))
    weight: Mapped[float] = mapped_column(Float)
    as_of: Mapped[date] = mapped_column(Date)  # 開示日
    source: Mapped[str] = mapped_column(String(80))


class ResearchRun(Base):
    """研究エンジンの実行結果。approval は人間の判断（pending / approved / rejected）。"""
    __tablename__ = "research_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(10), default="running")  # running / done / error
    params: Mapped[dict] = mapped_column(JSON)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    proposal: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 採用候補の設定（モデル・特徴量・重み）
    approval: Mapped[str] = mapped_column(String(10), default="pending")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


# ---- API を使わずに得た株価（CSV の手動取り込み・利用者の PC からの中継）。提供元ごとに分けて保存する ----
class ExternalBar(Base):
    """取り込み・中継で受け取った足。source は csv（手動取り込み）/ rss（MARKETSPEED II RSS の中継）。"""
    __tablename__ = "external_bars"
    __table_args__ = (UniqueConstraint("source", "code", "tf", "t", name="uq_external_bar"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(10))
    code: Mapped[str] = mapped_column(String(10))
    tf: Mapped[str] = mapped_column(String(4))  # 1m / 1d
    t: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 足の開始時刻
    o: Mapped[float] = mapped_column(Float)
    h: Mapped[float] = mapped_column(Float)
    l: Mapped[float] = mapped_column(Float)
    c: Mapped[float] = mapped_column(Float)
    v: Mapped[float] = mapped_column(Float)
    va: Mapped[float | None] = mapped_column(Float, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 受け取った日時（データの時刻とは別）


class ExternalQuote(Base):
    """中継で受け取った現在値・気配（銘柄ごとに最新の1行）。"""
    __tablename__ = "external_quotes"
    __table_args__ = (UniqueConstraint("source", "code", name="uq_external_quote"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(10))
    code: Mapped[str] = mapped_column(String(10))
    price: Mapped[float] = mapped_column(Float)
    prev_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    bid: Mapped[float | None] = mapped_column(Float, nullable=True)
    ask: Mapped[float | None] = mapped_column(Float, nullable=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # 値の時刻（Excel に表示された時刻）
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ExternalStock(Base):
    """取り込み・中継した銘柄の情報（利用者の入力。市場区分などは未確認なら「不明」）。"""
    __tablename__ = "external_stocks"
    __table_args__ = (UniqueConstraint("source", "code", name="uq_external_stock"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(10))
    code: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(100), default="")
    market: Mapped[str] = mapped_column(String(10), default="不明")
    topix100: Mapped[bool] = mapped_column(Boolean, default=False)
    shortable: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    filename: Mapped[str] = mapped_column(String(200), default="")
