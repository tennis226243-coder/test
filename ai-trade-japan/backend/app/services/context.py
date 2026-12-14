"""アプリ全体で共有する状態（設定・DB・データ提供元・取得済みデータ・AI・配信）。"""
from __future__ import annotations

import threading
from collections import Counter, OrderedDict
from datetime import datetime

from app.ai.llm import Explainer
from app.config import Config
from app.core.risk import RiskStatus, risk_status
from app.core.screening import ScreeningResult, screen
from app.core.settings_model import Mode, Settings
from app.data.market import JST, market_phase
from app.data.providers.base import DataStatus, MarketDataProvider, ProviderError
from app.data.store import STATE_MESSAGES, MarketStore, StockQuality, StoreProvider
from app.data.universe import StockInfo
from app.db.session import Database
from app.services.push import PushSender
from app.services.realtime import Hub


class AppContext:
    def __init__(self, cfg: Config, db: Database, sources: list[MarketDataProvider] | MarketDataProvider,
                 explainer: Explainer | None = None, load: bool = True):
        self.cfg = cfg
        self.db = db
        self.sources: list[MarketDataProvider] = sources if isinstance(sources, list) else [sources]
        for s in self.sources:  # DB から読む提供元（CSV の取り込み・RSS の中継）に DB を渡す
            if hasattr(s, "attach"):
                s.attach(db)
        self.store = MarketStore()
        self.provider = StoreProvider(self.store)  # 画面・判定は取得済みデータだけを読む
        self.explainer = explainer or Explainer(cfg.anthropic_api_key, cfg.llm_model, cfg.llm_enabled,
                                                usage_sink=self._record_llm_usage)
        self.push = PushSender(cfg)
        self.hub = Hub()
        self._cache: OrderedDict[tuple, ScreeningResult] = OrderedDict()
        self._lock = threading.Lock()
        self.refresh_mutex = threading.Lock()
        self.single_fetch_at: dict[str, float] = {}  # 個別銘柄の最終取得（連続取得の制限用）
        self.last_scan: datetime | None = None
        self.last_scan_error: str | None = None
        self._catalog: dict[str, StockInfo] | None = None
        from app.research.predict import Predictor
        self.predictor = Predictor()  # 研究モデル（AI総合予測）の学習結果。日ごとに作り直す
        if load:
            from app.services.refresh import load_store
            load_store(self)

    @property
    def is_sample(self) -> bool:
        return all(s.is_sample for s in self.sources)

    def now(self) -> datetime:
        if self.cfg.fixed_now:
            return datetime.fromisoformat(self.cfg.fixed_now).astimezone(JST)
        return datetime.now(JST)

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()

    # ---- データ状態 ----
    def quality(self, code: str, now: datetime | None = None) -> StockQuality:
        return self.store.quality(code, now or self.now(), self.cfg.stale_after_sec)

    def qualities(self, now: datetime) -> dict[str, StockQuality]:
        return {c: self.quality(c, now) for c in self.store.stocks}

    def data_status(self, now: datetime | None = None) -> DataStatus:
        """画面上部に出す全体のデータ状態。"""
        now = now or self.now()
        names = "・".join(s.label for s in self.sources)
        if not self.store.stocks:
            return DataStatus("none", None, names, STATE_MESSAGES["none"])
        qs = self.qualities(now)
        states = Counter(q.state for q in qs.values())
        usable = [q for q in qs.values() if q.state in ("realtime", "delayed", "sample", "daily", "eod_minute")]
        as_of = max((q.as_of for q in qs.values() if q.as_of and q.state not in ("error", "invalid")), default=None)
        if not usable:
            if states.get("stale"):
                return DataStatus("stale", as_of, names, STATE_MESSAGES["stale"])
            return DataStatus("error", as_of, names, STATE_MESSAGES["error"])
        top = Counter(q.state for q in usable).most_common(1)[0][0]
        msg = STATE_MESSAGES[top]
        bad = len(qs) - len(usable)
        if bad:
            msg += f"（{bad}銘柄は取得失敗・古い・不整合のため判定から除外）"
        return DataStatus(top, as_of, names, msg)  # type: ignore[arg-type]

    def catalog(self) -> dict[str, StockInfo]:
        """銘柄検索用の一覧（提供元の銘柄一覧）。"""
        if self._catalog is None:
            out: dict[str, StockInfo] = {}
            errors = []
            for s in self.sources:
                try:
                    for i in s.universe():
                        out.setdefault(i.code, i)
                except ProviderError as e:
                    errors.append(str(e))
            if not out and errors:
                raise ProviderError(errors[0])
            self._catalog = out
        return self._catalog

    def backtest_source(self) -> MarketDataProvider | None:
        """過去の分足を取得できる提供元（バックテスト用）。"""
        return next((s for s in self.sources if s.capabilities.history_intraday), None)

    def risk(self, settings: Settings, now: datetime) -> RiskStatus:
        from app.db.repo import trade_lites
        with self.db.SessionLocal() as s:
            return risk_status(trade_lites(s), settings, now.date())

    def screening(self, settings: Settings, mode: Mode, now: datetime | None = None) -> ScreeningResult:
        """同じデータ・同じ分・同じ設定・同じ資金状況なら計算結果を使い回す。"""
        now = now or self.now()
        risk = self.risk(settings, now)
        key = (self.store.version, mode, now.strftime("%Y%m%d%H%M"), settings.model_dump_json(),
               risk.allow_new, round(risk.capital_available))
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        res = screen(self.provider, settings, mode, now, risk, self.qualities(now))
        with self._lock:
            self._cache[key] = res
            while len(self._cache) > 8:
                self._cache.popitem(last=False)
        return res

    def market_open(self, now: datetime) -> bool:
        return market_phase(now) == "open"

    def _record_llm_usage(self, row: dict) -> None:
        from app.db.models import LlmUsage
        try:
            with self.db.SessionLocal() as s:
                s.add(LlmUsage(**row))
                s.commit()
        except Exception:  # 記録の失敗で解説の表示を止めない
            import logging
            logging.getLogger(__name__).warning("LLM 使用量の記録に失敗しました")
