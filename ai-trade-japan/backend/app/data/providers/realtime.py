"""リアルタイム（またはザラ場中に遅延配信）の株価 API 用の土台。

現時点では契約先が決まっていないため、具体的な実装はない（registry で選ぶとエラーになる）。
候補（いずれも利用者本人の口座・契約が前提。利用規約の確認は人間が行う）：
- kabuステーション API（三菱UFJ eスマート証券）：利用者の PC で動く kabuステーションに localhost で接続する方式。
- 立花証券 e支店 API：e支店の口座が前提。
実装するときは、このクラスを継承して intraday / quote などを実装し、capabilities の latency を
"realtime" または "delayed"（delay_sec を設定）にする。取得できない時間足を作り出してはいけない。
"""
from __future__ import annotations

from app.data.providers.base import Capabilities, MarketDataProvider

REALTIME_TEMPLATE = Capabilities(
    m1="native", m5="aggregated", m15="aggregated", daily="native", quote=True, volume=True, vwap=True,
    intraday_today=True, history_intraday=False, latency="realtime", min_refresh_interval_sec=30,
    notes="未実装（契約先が決まったら実装します）",
)


class RealtimeProvider(MarketDataProvider):
    """リアルタイム提供元の基底クラス（未実装）。"""
    name = "realtime"
    label = "リアルタイム API（未契約・未実装）"
    capabilities = REALTIME_TEMPLATE
