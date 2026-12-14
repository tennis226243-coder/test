from __future__ import annotations

from app.config import Config
from app.data.providers.base import MarketDataProvider, ProviderError

KNOWN = ("sample", "jquants", "public", "realtime", "csv", "rss")


def make_source(name: str, cfg: Config) -> MarketDataProvider:
    if name == "sample":
        from app.data.providers.sample import SampleProvider
        return SampleProvider()
    if name == "jquants":
        from app.data.providers.jquants import JQuantsProvider
        return JQuantsProvider(cfg.jquants_api_key or "", cfg.jquants_plan, cfg.jquants_minute_addon,
                               list(cfg.universe_codes))
    if name == "public":
        from app.data.providers.public import PublicDataProvider
        return PublicDataProvider()
    if name == "csv":
        from app.data.providers.external import CsvProvider
        return CsvProvider()
    if name == "rss":
        from app.data.providers.external import RssProvider
        return RssProvider()
    if name == "realtime":
        raise ProviderError("リアルタイムの株価 API は未契約・未実装です（docs/DATA_SOURCES.md を参照）")
    raise ProviderError(f"未対応のデータ提供元です: {name}（{', '.join(KNOWN)}）")


def make_sources(cfg: Config) -> list[MarketDataProvider]:
    """設定の優先順に提供元を作る。サンプルは実データと一緒に使えない（取り違えを防ぐ）。"""
    names = list(dict.fromkeys(cfg.data_sources)) or ["sample"]
    if "sample" in names and len(names) > 1:
        raise ProviderError("サンプルデータと実データの提供元は同時に設定できません（DATA_SOURCES）")
    return [make_source(n, cfg) for n in names]


def make_provider(cfg: Config) -> MarketDataProvider:
    """後方互換：先頭の提供元。"""
    return make_sources(cfg)[0]
