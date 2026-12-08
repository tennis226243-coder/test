"""環境変数による設定。API キーなどの秘密情報はここ（バックエンド）だけで扱う。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _list(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


@dataclass(frozen=True)
class Config:
    database_url: str = field(default_factory=lambda: os.environ.get("DATABASE_URL", "sqlite:///./data/app.db"))
    data_provider: str = field(default_factory=lambda: os.environ.get("DATA_PROVIDER", "sample"))
    jquants_refresh_token: str | None = field(default_factory=lambda: os.environ.get("JQUANTS_REFRESH_TOKEN"))
    anthropic_api_key: str | None = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY"))
    llm_model: str = field(default_factory=lambda: os.environ.get("LLM_MODEL", "claude-opus-5-5"))
    llm_enabled: bool = field(default_factory=lambda: os.environ.get("LLM_ENABLED", "1") == "1")
    vapid_public_key: str | None = field(default_factory=lambda: os.environ.get("VAPID_PUBLIC_KEY"))
    vapid_private_key: str | None = field(default_factory=lambda: os.environ.get("VAPID_PRIVATE_KEY"))
    vapid_subject: str = field(default_factory=lambda: os.environ.get("VAPID_SUBJECT", "mailto:admin@example.invalid"))
    access_token: str | None = field(default_factory=lambda: os.environ.get("APP_ACCESS_TOKEN") or None)
    cors_origins: list[str] = field(default_factory=lambda: _list("CORS_ORIGINS", "http://localhost:3000"))
    scan_interval_sec: int = field(default_factory=lambda: int(os.environ.get("SCAN_INTERVAL_SEC", "60")))
    scheduler_enabled: bool = field(default_factory=lambda: os.environ.get("SCHEDULER_ENABLED", "1") == "1")
    # 遅延とみなすまでの秒数（ザラ場中に最終データがこれより古いと「遅延」）
    stale_after_sec: int = field(default_factory=lambda: int(os.environ.get("STALE_AFTER_SEC", "180")))
    # テスト・デモ用：現在時刻を固定する（例 2026-12-08T10:30:00+09:00）
    fixed_now: str | None = field(default_factory=lambda: os.environ.get("FIXED_NOW") or None)


def load_config() -> Config:
    return Config()
