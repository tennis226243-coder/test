"""無料の公式 API から研究用データを取得する（スクレイピングはしない）。

| 提供元 | 内容 | 必要なもの |
|---|---|---|
| FRED / ALFRED（米セントルイス連銀） | 米金利・政策金利・CPI・雇用・原油・為替など | 無料の API キー（FRED_API_KEY） |
| e-Stat（政府統計の総合窓口） | 日本の CPI・鉱工業生産など | 無料のアプリケーションID（ESTAT_APP_ID）と統計表ID |
| EDINET API v2（金融庁） | 有価証券報告書などの提出日時（決算イベント） | 無料の API キー（EDINET_API_KEY） |

- キーがなければ取得せず「未取得（キー未設定）」と報告する。取得できなかった値を推測で埋めない。
- 時点管理：発表日時（released_at）は、提供元が示す公表日に基づき「その日の終わり」とする（実際より早く使わないため）。
  公表日が分からない値は、取得した日時を発表日時とする（取得より前の予測には使わない）。
- 第三者の著作権がある系列（S&P500・NASDAQ・ダウ・VIX など）は、既定では取得しない（FRED_THIRD_PARTY=1 で有効。利用条件は各自で確認）。
- 利用規約は人間が確認すること（この環境からは規約のページを読めなかった）。
"""
from __future__ import annotations

import logging
import re
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.market import JST
from app.db.models import CompanyFundamental, EconObservation

log = logging.getLogger(__name__)
# httpx は要求の URL（クエリに API キーを含む）を INFO で記録するため、この取得では WARNING 以上だけにする
logging.getLogger("httpx").setLevel(logging.WARNING)
NY = ZoneInfo("America/New_York")
UA = "ai-trade-japan/1.0 (personal research)"


@dataclass(frozen=True)
class Series:
    code: str  # アプリ内の系列名
    source_id: str  # 提供元での ID
    label: str
    kind: str  # market（改定なし・日次）/ macro（改定あり。ALFRED の公表履歴を使う）
    third_party: bool = False  # 第三者の著作権・利用条件がある系列


FRED_SERIES: list[Series] = [
    Series("US_10Y", "DGS10", "米国10年国債利回り", "market"),
    Series("US_FFR", "DFF", "米国の政策金利（実効FF金利）", "market"),
    Series("US_CPI", "CPIAUCSL", "米国CPI（総合）", "macro"),
    Series("US_PAYEMS", "PAYEMS", "米国の非農業部門雇用者数", "macro"),
    Series("US_UNRATE", "UNRATE", "米国の失業率", "macro"),
    Series("OIL_WTI", "DCOILWTICO", "原油（WTI）", "market"),
    Series("USDJPY", "DEXJPUS", "ドル円（H.10・正午NY）", "market"),
    Series("USDEUR", "DEXUSEU", "ユーロドル（H.10）", "market"),
    Series("COPPER", "PCOPPUSDM", "銅価格（IMF・月次）", "macro"),
    Series("JP_10Y", "IRLTLT01JPM156N", "日本の長期金利（OECD・月次）", "macro"),
    Series("SP500", "SP500", "S&P500", "market", third_party=True),
    Series("NASDAQ", "NASDAQCOM", "NASDAQ総合", "market", third_party=True),
    Series("DOW", "DJIA", "ダウ平均", "market", third_party=True),
    Series("VIX", "VIXCLS", "VIX", "market", third_party=True),
]


@dataclass
class FetchResult:
    source: str
    status: str  # ok / skipped / error
    message: str
    saved: int = 0
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"source": self.source, "status": self.status, "message": self.message, "saved": self.saved,
                "details": self.details}


def _end_of_day(d: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(d, time(23, 59), tz).astimezone(timezone.utc)


def _save_obs(db: Session, rows: list[dict]) -> int:
    """同じ（系列・期間・改定番号）が既にあれば保存しない。"""
    n = 0
    for r in rows:
        exists = db.scalar(select(EconObservation.id).where(
            EconObservation.series == r["series"], EconObservation.period == r["period"],
            EconObservation.revision == r["revision"]))
        if exists is None:
            db.add(EconObservation(**r))
            n += 1
    db.commit()
    return n


# ---- FRED / ALFRED ----
def fred_rows(s: Series, observations: list[dict], fetched_at: datetime, market_lag_days: int = 1) -> list[dict]:
    """FRED の observations をアプリの観測値に変換する。

    macro：realtime_start（その値が公表された日）ごとに改定番号を振る（ALFRED の公表履歴）。
    market：改定しない日次の系列。対象日の翌日（米国東部）の終わりを発表日時とする（公表の遅れに対して保守的）。
    値が "."（欠損）の行は保存しない。
    """
    out: list[dict] = []
    by_period: dict[str, list[dict]] = {}
    for o in observations:
        if o.get("value") in (None, ".", ""):
            continue
        by_period.setdefault(o["date"], []).append(o)
    for period, obs in by_period.items():
        obs.sort(key=lambda o: o.get("realtime_start", period))
        for rev, o in enumerate(obs):
            if s.kind == "macro":
                released = _end_of_day(date.fromisoformat(o["realtime_start"]), NY)
            else:
                released = _end_of_day(date.fromisoformat(period) + timedelta(days=market_lag_days), NY)
            out.append({"series": s.code, "period": period, "revision": rev if s.kind == "macro" else 0,
                        "value": float(o["value"]), "released_at": released, "fetched_at": fetched_at,
                        "source": f"FRED:{s.source_id}"})
            if s.kind != "macro":
                break
    return out


def fetch_fred(db: Session, api_key: str | None, start: date, client: httpx.Client | None = None,
               third_party: bool = False, now: datetime | None = None) -> FetchResult:
    if not api_key:
        return FetchResult("FRED", "skipped", "未取得：FRED の API キー（FRED_API_KEY）が設定されていません")
    c = client or httpx.Client(timeout=30, headers={"User-Agent": UA})
    fetched_at = now or datetime.now(timezone.utc)
    saved, details, errors = 0, {}, []
    for s in FRED_SERIES:
        if s.third_party and not third_party:
            details[s.code] = "第三者の利用条件があるため取得していません"
            continue
        params = {"series_id": s.source_id, "api_key": api_key, "file_type": "json",
                  "observation_start": start.isoformat()}
        if s.kind == "macro":  # 公表の履歴（改定前の値を含む）
            params |= {"realtime_start": start.isoformat(), "realtime_end": "9999-12-31"}
        try:
            r = c.get("https://api.stlouisfed.org/fred/series/observations", params=params)
            r.raise_for_status()
            rows = fred_rows(s, r.json().get("observations", []), fetched_at)
            n = _save_obs(db, rows)
            saved += n
            details[s.code] = f"{len(rows)}件（新規 {n}件）"
        except (httpx.HTTPError, ValueError, KeyError) as e:
            # API キーを含む URL をログに出さない
            msg = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else type(e).__name__
            errors.append(f"{s.code}: {msg}")
            details[s.code] = f"取得失敗（{msg}）"
    status = "ok" if not errors else ("error" if saved == 0 else "ok")
    return FetchResult("FRED", status, "取得しました" if not errors else "一部取得できませんでした：" + "、".join(errors),
                       saved, details)


# ---- e-Stat ----
@dataclass(frozen=True)
class EstatTable:
    code: str
    stats_data_id: str
    label: str
    filters: dict  # 例: {"cdCat01": "0001"}（統計表ごとに異なる。e-Stat の画面で確認する）


def parse_estat_tables(raw: str | None) -> list[EstatTable]:
    """"JP_CPI:0003427113:cdCat01=0001;JP_IP:..." の形式（ID は利用者が e-Stat で確認して設定する）。

    形式が正しくなければ ValueError。"""
    out = []
    for part in filter(None, (raw or "").strip().split(";")):
        code, sid, *rest = part.strip().split(":")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,30}", code) or not re.fullmatch(r"\d{6,12}", sid) or len(rest) > 1:
            raise ValueError(f"e-Stat の統計表の指定が正しくありません：{part.strip()[:40]}")
        pairs = rest[0].split(",") if rest and rest[0] else []
        if any(not re.fullmatch(r"cd[A-Za-z0-9]+=[A-Za-z0-9_]+", kv) for kv in pairs):
            raise ValueError(f"e-Stat の絞り込み条件が正しくありません：{part.strip()[:40]}")
        out.append(EstatTable(code, sid, code, dict(kv.split("=", 1) for kv in pairs)))
    return out


def estat_tables_from_env() -> list[EstatTable]:
    """環境変数 ESTAT_TABLES から読む。"""
    return parse_estat_tables(os.environ.get("ESTAT_TABLES"))


def _estat_period(time_code: str) -> str | None:
    """e-Stat の時間コード（例 2026000909 = 2026年9月）を YYYY-MM にする。月次以外は None。"""
    if (len(time_code) == 10 and time_code[4:6] == "00" and time_code[6:8] == time_code[8:10]
            and time_code[8:10].isdigit() and 1 <= int(time_code[8:10]) <= 12):
        return f"{time_code[:4]}-{time_code[8:10]}"
    return None


def fetch_estat(db: Session, app_id: str | None, tables: list[EstatTable], client: httpx.Client | None = None,
                now: datetime | None = None) -> FetchResult:
    if not app_id:
        return FetchResult("e-Stat", "skipped", "未取得：e-Stat のアプリケーションID（ESTAT_APP_ID）が設定されていません")
    if not tables:
        return FetchResult("e-Stat", "skipped", "未取得：取得する統計表（ESTAT_TABLES）が設定されていません（アプリの「無料データ」画面で設定できます）")
    c = client or httpx.Client(timeout=60, headers={"User-Agent": UA})
    fetched_at = now or datetime.now(timezone.utc)
    saved, details, errors = 0, {}, []
    for tb in tables:
        try:
            r = c.get("https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData",
                      params={"appId": app_id, "statsDataId": tb.stats_data_id, **tb.filters})
            r.raise_for_status()
            body = r.json()["GET_STATS_DATA"]
            values = body["STATISTICAL_DATA"]["DATA_INF"]["VALUE"]
            rows = []
            for v in values if isinstance(values, list) else [values]:
                period = _estat_period(v.get("@time", ""))
                try:
                    val = float(v["$"])
                except (KeyError, ValueError):
                    continue  # 「-」「…」など数値でない値は保存しない
                if period:
                    # 公表日時は API の値ごとには分からないため、取得日時を発表日時とする（それより前の予測には使わない）
                    rows.append({"series": tb.code, "period": period, "revision": 0, "value": val,
                                 "released_at": fetched_at, "fetched_at": fetched_at,
                                 "source": f"e-Stat:{tb.stats_data_id}"})
            n = _save_obs(db, rows)
            saved += n
            details[tb.code] = f"{len(rows)}件（新規 {n}件）"
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            msg = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else type(e).__name__
            errors.append(f"{tb.code}: {msg}")
            details[tb.code] = f"取得失敗（{msg}）"
    return FetchResult("e-Stat", "ok" if saved or not errors else "error",
                       "取得しました" if not errors else "一部取得できませんでした：" + "、".join(errors), saved, details)


# ---- EDINET API v2 ----
EDINET_DOC_TYPES = {"120": "有価証券報告書", "140": "四半期報告書", "160": "半期報告書", "180": "臨時報告書"}


def edinet_rows(results: list[dict], codes: set[str], fetched_at: datetime) -> list[dict]:
    out = []
    for d in results:
        sec = (d.get("secCode") or "")[:4]
        if sec not in codes or d.get("docTypeCode") not in EDINET_DOC_TYPES or not d.get("submitDateTime"):
            continue
        sub = datetime.strptime(d["submitDateTime"], "%Y-%m-%d %H:%M").replace(tzinfo=JST)
        out.append({"code": sec, "period": d.get("periodEnd") or "", "disclosed_at": sub, "fetched_at": fetched_at,
                    "metrics": {"doc_type": EDINET_DOC_TYPES[d["docTypeCode"]], "doc_id": d.get("docID"),
                                "description": d.get("docDescription")},
                    "source": "EDINET"})
    return out


def fetch_edinet(db: Session, api_key: str | None, days: list[date], codes: set[str],
                 client: httpx.Client | None = None, now: datetime | None = None) -> FetchResult:
    """指定した日の提出書類一覧から、対象銘柄の報告書の提出日時を保存する（本文・XBRL の数値は未対応）。"""
    if not api_key:
        return FetchResult("EDINET", "skipped", "未取得：EDINET の API キー（EDINET_API_KEY）が設定されていません")
    c = client or httpx.Client(timeout=30, headers={"User-Agent": UA})
    fetched_at = now or datetime.now(timezone.utc)
    saved, errors = 0, []
    for d in days:
        try:
            r = c.get("https://api.edinet-fsa.go.jp/api/v2/documents.json",
                      params={"date": d.isoformat(), "type": 2, "Subscription-Key": api_key})
            r.raise_for_status()
            for row in edinet_rows(r.json().get("results") or [], codes, fetched_at):
                exists = db.scalar(select(CompanyFundamental.id).where(
                    CompanyFundamental.code == row["code"], CompanyFundamental.period == row["period"],
                    CompanyFundamental.disclosed_at == row["disclosed_at"]))
                if exists is None:
                    db.add(CompanyFundamental(**row))
                    saved += 1
            db.commit()
        except (httpx.HTTPError, ValueError, KeyError) as e:
            msg = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else type(e).__name__
            errors.append(f"{d}: {msg}")
    return FetchResult("EDINET", "ok" if saved or not errors else "error",
                       f"{len(days)}日分の提出書類を確認しました" if not errors else "一部取得できませんでした：" + "、".join(errors[:5]),
                       saved)


def fetch_all(db: Session, codes: set[str], start: date, today: date, edinet_days: int = 30,
              client: httpx.Client | None = None, keys: Callable[[str], str | None] | None = None) -> list[FetchResult]:
    """設定されているキーで取れる無料データをすべて取得する。キーがないものは「未取得」と報告する。

    keys はキーの名前から値を返す関数（既定は環境変数）。"""
    get = keys or os.environ.get
    days = [today - timedelta(days=i) for i in range(edinet_days)]
    try:
        tables = parse_estat_tables(get("ESTAT_TABLES"))
        estat = fetch_estat(db, get("ESTAT_APP_ID"), tables, client)
    except ValueError as e:
        estat = FetchResult("e-Stat", "error", str(e))
    return [
        fetch_fred(db, get("FRED_API_KEY"), start, client, os.environ.get("FRED_THIRD_PARTY") == "1"),
        estat,
        fetch_edinet(db, get("EDINET_API_KEY"), days, codes, client),
    ]
