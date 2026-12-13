"""時点管理（point-in-time）のデータ読み出しと、データの取得状況の一覧。

過去のある時点 t の予測には「t より前に発表され、t より前に取得できた値」だけを使う。
改定値は、その改定が発表された時点より前の予測には使わない。
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CompanyFundamental, EconObservation, NewsItem, RegionalExposure


@dataclass(frozen=True)
class Obs:
    series: str
    period: str
    value: float
    revision: int
    released_at: datetime
    source: str


def econ_as_of(db: Session, series: str, t: datetime, limit: int = 60) -> list[Obs]:
    """時点 t で分かっていた系列の値（対象期間ごとに、t までに発表された最新の改定）。古い順。"""
    rows = db.scalars(select(EconObservation).where(EconObservation.series == series,
                                                    EconObservation.released_at <= t)).all()
    best: dict[str, EconObservation] = {}
    for r in rows:
        cur = best.get(r.period)
        if cur is None or r.revision > cur.revision:
            best[r.period] = r
    out = [Obs(r.series, r.period, r.value, r.revision, r.released_at, r.source) for r in best.values()]
    out.sort(key=lambda o: o.period)
    return out[-limit:]


def zscore_as_of(db: Session, series: str, t: datetime, window: int = 36) -> float | None:
    """Z = (X − μ) / σ。μ・σ は t までに分かっていた値（直前 window 期間）だけで計算する。"""
    obs = econ_as_of(db, series, t, window + 1)
    if len(obs) < 8:
        return None
    vals = [o.value for o in obs]
    hist, x = vals[:-1], vals[-1]
    mu = sum(hist) / len(hist)
    sd = (sum((v - mu) ** 2 for v in hist) / len(hist)) ** 0.5
    return None if sd == 0 else (x - mu) / sd


def fundamentals_as_of(db: Session, code: str, t: datetime) -> CompanyFundamental | None:
    return db.scalar(select(CompanyFundamental).where(CompanyFundamental.code == code,
                                                      CompanyFundamental.disclosed_at <= t)
                     .order_by(CompanyFundamental.disclosed_at.desc()).limit(1))


def exposures_as_of(db: Session, code: str, d: date) -> dict[str, float]:
    rows = db.scalars(select(RegionalExposure).where(RegionalExposure.code == code,
                                                     RegionalExposure.as_of <= d)).all()
    latest: dict[str, RegionalExposure] = {}
    for r in rows:
        if r.region not in latest or r.as_of > latest[r.region].as_of:
            latest[r.region] = r
    return {k: v.weight for k, v in latest.items()}


def news_as_of(db: Session, code: str | None, t: datetime, limit: int = 50) -> list[NewsItem]:
    """t までに公開・取得されたニュース（取得日時が t より後のものは、その時点では知り得ないので除く）。"""
    q = select(NewsItem).where(NewsItem.published_at <= t, NewsItem.fetched_at <= t)
    if code:
        q = q.where(NewsItem.code == code)
    return list(db.scalars(q.order_by(NewsItem.published_at.desc()).limit(limit)).all())


def news_dedupe_key(title: str, body: str = "") -> str:
    """表記ゆれ（全角半角・空白・記号）をそろえた見出しと本文の先頭からハッシュを作る。"""
    def norm(s: str) -> str:
        s = unicodedata.normalize("NFKC", s).lower()
        return re.sub(r"[\s\W_]+", "", s)
    return hashlib.sha256((norm(title) + "|" + norm(body)[:200]).encode()).hexdigest()


# ---- データの取得状況（画面と最終報告で使う）----
@dataclass(frozen=True)
class DomainStatus:
    key: str
    label: str
    status: str  # sample / partial / missing / available
    detail: str
    needs: str  # 人間の対応


def data_catalog(db: Session, is_sample: bool) -> list[DomainStatus]:
    def count(model) -> int:
        return len(db.scalars(select(model.id).limit(1)).all())
    price = "sample" if is_sample else "available"
    price_detail = "サンプル（合成データ）。実際の株価ではありません" if is_sample else "取得済みの株価（データ状態は銘柄ごとに表示）"
    econ = count(EconObservation)
    series = sorted(set(db.scalars(select(EconObservation.series).distinct()).all())) if econ else []
    fund = count(CompanyFundamental)
    news = count(NewsItem)
    reg = count(RegionalExposure)
    return [
        DomainStatus("technical", "テクニカル", price, price_detail, "J-Quants の契約と認証情報（実データの場合）"),
        DomainStatus("supply_demand", "需給（出来高・売買代金・VWAP）", price, price_detail
                     + "。信用残・空売り比率は未取得", "J-Quants の信用取引・空売り API（契約プランによる）"),
        DomainStatus("market", "市場指数（TOPIX・日経平均）", price, price_detail, "J-Quants の指数 API"),
        DomainStatus("industry", "産業（東証33業種）", "partial",
                     "業種は手入力の暫定対応表（要確認）。業種指数は未取得のため同業種の銘柄の平均で代用",
                     "J-Quants 上場銘柄情報（Sector33Code）・業種別指数"),
        DomainStatus("macro", "マクロ経済（日本・世界）", "available" if econ else "missing",
                     (f"保存済み：{'、'.join(series)}（それ以外の指標は未取得）" if econ
                      else "未取得（米国指数・金利・VIX・為替・CPI・GDP など）"),
                     "FRED（無料キー）・e-Stat（無料アプリケーションID）の登録と、この環境のネットワーク許可"),
        DomainStatus("regional", "地域", "available" if reg else "missing",
                     "保存済みの地域エクスポージャーあり" if reg else "未取得（地域別売上の構成がない）",
                     "有価証券報告書のセグメント情報（EDINET API）など"),
        DomainStatus("company", "企業（財務・決算）", "available" if fund else "missing",
                     "EDINET の提出日時あり（財務の数値は未取得）" if fund else "未取得",
                     "EDINET API（無料キー）・J-Quants 財務情報（Free プランは遅延あり）"),
        DomainStatus("news", "ニュース・センチメント", "available" if news else "missing",
                     "保存済みのニュースあり" if news else "未取得", "利用規約で許可されたニュース配信 API の契約"),
    ]
