"""環境変数による設定。API キーなどの秘密情報はここ（バックエンド）だけで扱う。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _list(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


DEFAULT_CODES = ("7203,6758,8306,9984,8035,6861,7974,9983,6501,8316,6098,4063,9432,9101,6920,6857,6146,"
                 "7011,7013,3778,4385,4755,5032,2702,9348,5595,4592")


@dataclass(frozen=True)
class Config:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite:///./data/app.db"))
    # 株価データ提供元（優先順・カンマ区切り）。例: "jquants"。サンプルと実データの併用はできない。
    data_sources: list[str] = field(default_factory=lambda: _list(
        "DATA_SOURCES", os.environ.get("DATA_PROVIDER", "sample")))
    jquants_api_key: str | None = field(default_factory=lambda: os.environ.get("JQUANTS_API_KEY") or None)
    jquants_plan: str = field(default_factory=lambda: os.environ.get("JQUANTS_PLAN", "free"))
    jquants_minute_addon: bool = field(default_factory=lambda: os.environ.get("JQUANTS_MINUTE_ADDON", "0").lower() in ("1", "true", "yes"))
    # 実データで更新する銘柄（ウォッチリストの銘柄も加える）
    universe_codes: list[str] = field(default_factory=lambda: _list("UNIVERSE_CODES", DEFAULT_CODES))
    refresh_timeout_sec: int = field(default_factory=lambda: int(os.environ.get("REFRESH_TIMEOUT_SEC", "300")))
    # API 全体のレート制限（1分あたり・接続元ごと）
    rate_limit_per_min: int = field(default_factory=lambda: int(os.environ.get("RATE_LIMIT_PER_MIN", "300")))
    anthropic_api_key: str | None = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY"))
    llm_model: str = field(default_factory=lambda: os.environ.get("LLM_MODEL", "claude-opus-5-5"))
    llm_enabled: bool = field(default_factory=lambda: os.environ.get("LLM_ENABLED", "1") == "1")
    vapid_public_key: str | None = field(default_factory=lambda: os.environ.get("VAPID_PUBLIC_KEY"))
    vapid_private_key: str | None = field(default_factory=lambda: os.environ.get("VAPID_PRIVATE_KEY"))
    vapid_subject: str = field(default_factory=lambda: os.environ.get("VAPID_SUBJECT", "mailto:admin@example.invalid"))
    access_token: str | None = field(default_factory=lambda: os.environ.get("APP_ACCESS_TOKEN") or None)
    cors_origins: list[str] = field(default_factory=lambda: _list("CORS_ORIGINS", "http://localhost:3000"))
    scheduler_enabled: bool = field(default_factory=lambda: os.environ.get("SCHEDULER_ENABLED", "1") == "1")
    # AI総合予測のモデル学習を要求の中で行う（テスト用）。通常は別スレッドで学習し、終わるまで「学習中」を返す
    research_sync_training: bool = field(default_factory=lambda: os.environ.get("RESEARCH_SYNC_TRAINING", "0") == "1")
    # ザラ場中に最終データがこの秒数より古いと「データが古い」（新規の候補を出さない）
    stale_after_sec: int = field(default_factory=lambda: int(os.environ.get("STALE_AFTER_SEC", "180")))
    # 無料データ（FRED・e-Stat・EDINET）のキーを画面から登録したときの保存先（バックエンドのみ。所有者だけが読める）
    free_keys_file: str = field(default_factory=lambda: os.environ.get("FREE_KEYS_FILE", "./data/free_keys.json"))
    # テスト・デモ用：現在時刻を固定する（例 2026-12-08T10:30:00+09:00）
    fixed_now: str | None = field(default_factory=lambda: os.environ.get("FIXED_NOW") or None)


def load_config() -> Config:
    return Config()
