"""サンプル用の銘柄一覧。

実データ（J-Quants）では上場銘柄情報 API から取得する。ここでの市場区分・貸借区分は
サンプル表示用の設定値で、最新の正式情報ではない。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StockInfo:
    code: str
    name: str
    market: str  # プライム / スタンダード / グロース
    shortable: bool  # 貸借銘柄（空売り可）
    topix100: bool
    base_price: float  # サンプル生成の基準価格
    daily_vol: float  # サンプル生成の日次変動率
    liquidity: float  # サンプル生成の出来高の規模（株数/日）


SAMPLE_UNIVERSE: list[StockInfo] = [
    StockInfo("7203", "トヨタ自動車", "プライム", True, True, 2850, 0.015, 30_000_000),
    StockInfo("6758", "ソニーグループ", "プライム", True, True, 3600, 0.018, 12_000_000),
    StockInfo("8306", "三菱UFJフィナンシャル・グループ", "プライム", True, True, 2050, 0.017, 60_000_000),
    StockInfo("9984", "ソフトバンクグループ", "プライム", True, True, 16500, 0.030, 15_000_000),
    StockInfo("8035", "東京エレクトロン", "プライム", True, True, 31000, 0.028, 4_000_000),
    StockInfo("6861", "キーエンス", "プライム", True, True, 58000, 0.016, 600_000),
    StockInfo("7974", "任天堂", "プライム", True, True, 12500, 0.020, 6_000_000),
    StockInfo("9983", "ファーストリテイリング", "プライム", True, True, 52000, 0.017, 900_000),
    StockInfo("6501", "日立製作所", "プライム", True, True, 4300, 0.019, 10_000_000),
    StockInfo("8316", "三井住友フィナンシャルグループ", "プライム", True, True, 4100, 0.017, 9_000_000),
    StockInfo("6098", "リクルートホールディングス", "プライム", True, True, 9800, 0.021, 4_000_000),
    StockInfo("4063", "信越化学工業", "プライム", True, True, 4800, 0.017, 6_000_000),
    StockInfo("9432", "NTT", "プライム", True, True, 152, 0.010, 150_000_000),
    StockInfo("9101", "日本郵船", "プライム", True, True, 5200, 0.022, 5_000_000),
    StockInfo("6920", "レーザーテック", "プライム", True, True, 18500, 0.035, 3_000_000),
    StockInfo("6857", "アドバンテスト", "プライム", True, True, 15500, 0.032, 8_000_000),
    StockInfo("6146", "ディスコ", "プライム", True, True, 45000, 0.030, 900_000),
    StockInfo("7011", "三菱重工業", "プライム", True, True, 3900, 0.026, 25_000_000),
    StockInfo("7013", "IHI", "プライム", True, False, 2900, 0.027, 8_000_000),
    StockInfo("3778", "さくらインターネット", "プライム", True, False, 4200, 0.045, 3_000_000),
    StockInfo("4385", "メルカリ", "プライム", True, False, 2600, 0.032, 3_500_000),
    StockInfo("4755", "楽天グループ", "プライム", True, False, 980, 0.025, 15_000_000),
    StockInfo("5032", "ANYCOLOR", "プライム", False, False, 5300, 0.035, 900_000),
    StockInfo("2702", "日本マクドナルドホールディングス", "スタンダード", True, False, 6200, 0.010, 250_000),
    StockInfo("9348", "ispace", "グロース", False, False, 820, 0.055, 4_000_000),
    StockInfo("5595", "QPS研究所", "グロース", False, False, 1450, 0.060, 3_000_000),
    StockInfo("4592", "サンバイオ", "グロース", False, False, 1100, 0.055, 2_500_000),
    StockInfo("9999", "（サンプル）低流動銘柄", "スタンダード", False, False, 520, 0.030, 15_000),
]


@dataclass(frozen=True)
class IndexInfo:
    code: str
    name: str
    base_price: float
    daily_vol: float


SAMPLE_INDICES: list[IndexInfo] = [
    IndexInfo("N225", "日経平均株価", 50200.0, 0.012),
    IndexInfo("TOPIX", "TOPIX", 3350.0, 0.010),
]
