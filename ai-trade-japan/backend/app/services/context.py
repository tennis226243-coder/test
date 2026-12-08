"""アプリ全体で共有する状態（設定・DB・データ提供元・AI・配信）。"""
from __future__ import annotations

import threading
from collections import OrderedDict
from datetime import datetime, timedelta

from app.ai.llm import Explainer
from app.config import Config
from app.core.risk import RiskStatus, risk_status
from app.core.screening import ScreeningResult, screen
from app.core.settings_model import Mode, Settings
from app.data.market import JST, market_phase
from app.data.providers.base import DataStatus, MarketDataProvider, ProviderError
from app.db.session import Database
from app.services.push import PushSender
from app.services.realtime import Hub


class AppContext:
    def __init__(self, cfg: Config, db: Database, provider: MarketDataProvider,
                 explainer: Explainer | None = None):
        self.cfg = cfg
        self.db = db
        self.provider = provider
        self.explainer = explainer or Explainer(cfg.anthropic_api_key, cfg.llm_model, cfg.llm_enabled)
        self.push = PushSender(cfg)
        self.hub = Hub()
        self._cache: OrderedDict[tuple, ScreeningResult] = OrderedDict()
        self._lock = threading.Lock()
        self.last_scan: datetime | None = None
        self.last_scan_error: str | None = None

    def now(self) -> datetime:
        if self.cfg.fixed_now:
            return datetime.fromisoformat(self.cfg.fixed_now).astimezone(JST)
        return datetime.now(JST)

    def data_status(self, now: datetime | None = None) -> DataStatus:
        now = now or self.now()
        try:
            st = self.provider.status(now)
        except ProviderError as e:
            return DataStatus("error", None, self.provider.name, str(e))
        if st.state == "realtime" and market_phase(now) == "open":
            if st.as_of is None or now - st.as_of > timedelta(seconds=self.cfg.stale_after_sec):
                st = DataStatus("delayed", st.as_of, st.provider, "最新のデータが届いていません（遅延しています）")
        return st

    def risk(self, settings: Settings, now: datetime) -> RiskStatus:
        from app.db.repo import trade_lites
        with self.db.SessionLocal() as s:
            return risk_status(trade_lites(s), settings, now.date())

    def screening(self, settings: Settings, mode: Mode, now: datetime | None = None) -> ScreeningResult:
        """同じ分・同じ設定・同じ資金状況なら計算結果を使い回す。"""
        now = now or self.now()
        risk = self.risk(settings, now)
        key = (mode, now.strftime("%Y%m%d%H%M"), settings.model_dump_json(), risk.allow_new,
               round(risk.capital_available))
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        res = screen(self.provider, settings, mode, now, risk)
        with self._lock:
            self._cache[key] = res
            while len(self._cache) > 8:
                self._cache.popitem(last=False)
        return res
