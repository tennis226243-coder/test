from __future__ import annotations

from app.config import Config
from app.data.providers.base import MarketDataProvider, ProviderError


def make_provider(cfg: Config) -> MarketDataProvider:
    if cfg.data_provider == "sample":
        from app.data.providers.sample import SampleProvider
        return SampleProvider()
    if cfg.data_provider == "jquants":
        from app.data.providers.jquants import JQuantsProvider
        return JQuantsProvider(cfg.jquants_refresh_token or "")
    raise ProviderError(f"未対応のデータ提供元です: {cfg.data_provider}")
