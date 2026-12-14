"""AI TRADE JAPAN：楽天証券 MARKETSPEED II RSS の中継プログラム（利用者の Windows PC で動かす）。

Excel（MARKETSPEED II RSS の関数で株価を表示しているブック）を開いたまま、このプログラムを起動すると、
数秒ごとにシートの値を読み、AI TRADE JAPAN のサーバーへ送ります。発注はしません。

必要なもの：Windows、Excel、MARKETSPEED II（ログイン中・RSS 接続中）、Python 3.10 以降、pywin32
  pip install pywin32

使い方：
  1. rss_bridge.example.ini を rss_bridge.ini という名前でコピーし、中身を自分の環境に合わせる
  2. 合言葉をサーバーに設定している場合は、環境変数 ATJ_TOKEN に合言葉を入れる（ini には書かない）
  3. python rss_bridge.py --check   … 読み取りだけ行い、結果を表示する（送信しない）
  4. python rss_bridge.py           … 中継を始める（止めるときは Ctrl+C）

注意：
  - RSS で取得したデータの利用条件（個人利用・第三者への提供の禁止など）は、ご自身で確認してください。
  - Excel が値を更新していない（MARKETSPEED II が切断・ログアウトしている）ときは、同じ値を送り続けません。
    サーバー側では受信が止まると「データが古い」と表示されます。
"""
from __future__ import annotations

import argparse
import configparser
import json
import math
import os
import re
import sys
import time as _time
import urllib.error
import urllib.request
from datetime import date, datetime, time, timedelta

ALIASES = {
    "code": ("銘柄コード", "コード", "code"),
    "name": ("銘柄名称", "銘柄名", "name"),
    "date": ("日付", "年月日", "date"),
    "time": ("時刻", "時間", "time"),
    "o": ("始値", "open"),
    "h": ("高値", "high"),
    "l": ("安値", "low"),
    "c": ("終値", "close"),
    "v": ("出来高", "volume"),
    "va": ("売買代金",),
    "price": ("現在値", "price"),
    "prev_close": ("前日終値",),
    "ask": ("最良売気配値", "売気配"),
    "bid": ("最良買気配値", "買気配"),
    "qtime": ("現在値詳細時刻", "現在値時刻"),
}
INDEX_CODES = ("N225", "TOPIX")


def _norm(s: object) -> str:
    return re.sub(r"[\s　()（）]", "", str(s or "")).lower()


LOOKUP = {_norm(a): k for k, al in ALIASES.items() for a in al}


def header_map(cells) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, c in enumerate(cells):
        k = LOOKUP.get(_norm(c))
        if k and k not in out:
            out[k] = i
    return out


def norm_code(raw: object) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    s = re.sub(r"\.(T|JP|TSE)$", "", str(raw).strip().upper())
    return s if s in INDEX_CODES or re.fullmatch(r"[0-9][0-9A-Z]{3}", s) else None


def num(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        x = float(raw)
    else:
        s = str(raw).strip().replace(",", "")
        try:
            x = float(s)
        except ValueError:
            return None
    return x if math.isfinite(x) else None


def as_date(raw: object) -> date | None:
    if isinstance(raw, datetime):  # Excel の日付（pywin32 はタイムゾーン付きで返すが、値は Excel の表示どおり）
        return raw.replace(tzinfo=None).date() if raw.year >= 1900 else None
    if isinstance(raw, date):
        return raw
    m = re.match(r"^(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})", str(raw or "").strip())
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def as_time(raw: object) -> time | None:
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=None).time().replace(microsecond=0)
    if isinstance(raw, time):
        return raw.replace(microsecond=0)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and 0 <= raw < 1:
        sec = round(raw * 86400)
        return time(sec // 3600 % 24, sec // 60 % 60, sec % 60)
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?", str(raw or "").strip())
    if not m or int(m[1]) > 23:
        return None
    return time(int(m[1]), int(m[2]), int(m[3] or 0))


def _blank(cells) -> bool:
    return all(c is None or str(c).strip() == "" for c in cells)


def parse_bars(rows, tf: str, bar_time: str, default_code: str | None = None) -> tuple[list[dict], dict[str, str], int]:
    """表から足を読む。見出し（日付・始値・高値・安値・終値・出来高）の行から下を足として読む。

    「銘柄コード | 7203」の行があれば、そこから下はその銘柄。1分足の時刻は bar_time（start/end）で開始時刻にそろえる。
    戻り値：(足, 銘柄名, 読めなかった行数)
    """
    out: list[dict] = []
    names: dict[str, str] = {}
    hm: dict[str, int] = {}
    code = default_code
    skipped = 0
    for row in rows:
        cells = list(row) if isinstance(row, (list, tuple)) else [row]
        cand = header_map(cells)
        if {"o", "h", "l", "c", "date"} <= cand.keys():
            hm = cand
            continue
        if "code" in cand and len(cand) <= 2 and not ({"o", "c"} & cand.keys()):
            j = cand["code"]
            rest = [c for c in cells[j + 1:] if c is not None and str(c).strip() != ""]
            if rest and norm_code(rest[0]):
                code = norm_code(rest[0])
                if len(rest) > 1 and num(rest[1]) is None:
                    names[code] = str(rest[1]).strip()
            continue
        if not hm or _blank(cells):
            continue

        def cell(k):
            j = hm.get(k)
            return cells[j] if j is not None and j < len(cells) else None

        c_ = norm_code(cell("code")) if "code" in hm else code
        d = as_date(cell("date"))
        vals = [num(cell(k)) for k in ("o", "h", "l", "c", "v")]
        if c_ is None or d is None or any(x is None for x in vals):
            skipped += 1  # 約定のない足（空欄）など
            continue
        if tf == "1m":
            t = as_time(cell("time"))
            if t is None:
                skipped += 1
                continue
            ts = datetime.combine(d, t)
            if bar_time == "end":
                ts -= timedelta(minutes=1)
        else:
            ts = datetime.combine(d, time(0))
        if "name" in hm and cell("name"):
            names.setdefault(c_, str(cell("name")).strip())
        o, h, lo, c, v = vals
        out.append({"code": c_, "tf": tf, "t": ts.isoformat(timespec="seconds"), "o": o, "h": h, "l": lo, "c": c,
                    "v": v, "va": num(cell("va"))})
    return out, names, skipped


def parse_quotes(rows, today: date) -> tuple[list[dict], dict[str, str], int]:
    """現在値の表（見出しに 銘柄コード・現在値・現在値詳細時刻 など）を読む。時刻がない行は送らない。"""
    out: list[dict] = []
    names: dict[str, str] = {}
    hm: dict[str, int] = {}
    skipped = 0
    for row in rows:
        cells = list(row) if isinstance(row, (list, tuple)) else [row]
        cand = header_map(cells)
        if {"code", "price"} <= cand.keys():
            hm = cand
            continue
        if not hm or _blank(cells):
            continue

        def cell(k):
            j = hm.get(k)
            return cells[j] if j is not None and j < len(cells) else None

        code, price, t = norm_code(cell("code")), num(cell("price")), as_time(cell("qtime"))
        if code is None or price is None or t is None:
            skipped += 1
            continue
        if cell("name"):
            names[code] = str(cell("name")).strip()
        out.append({"code": code, "price": price, "prev_close": num(cell("prev_close")), "bid": num(cell("bid")),
                    "ask": num(cell("ask")), "as_of": datetime.combine(today, t).isoformat(timespec="seconds")})
    return out, names, skipped


def bar_time_hint(bars: list[dict]) -> str:
    """1分足の時刻が「開始」か「終了」かの目安（設定の確認用）。"""
    first: dict[str, str] = {}
    for b in bars:
        day = b["t"][:10]
        tm = b["t"][11:16]
        first[day] = min(first.get(day, "99:99"), tm)
    if not first:
        return "1分足が読めていません"
    starts = sorted(set(first.values()))
    if "09:00" in starts:
        return "各日の最初の足が 09:00（開始時刻）です。bar_time = start が正しいと考えられます"
    if "08:59" in starts:
        return "各日の最初の足が 08:59 になりました。bar_time = start に直してください"
    return (f"各日の最初の足の時刻：{', '.join(starts[:5])}（取引の多い銘柄なら 09:00 になるはずです。"
            "09:01 になっていれば bar_time = end に直してください）")


# ---- Excel ----
def read_sheet(workbook: str, sheet: str):
    import win32com.client  # pywin32（Windows のみ）

    xl = win32com.client.GetActiveObject("Excel.Application")
    ws = xl.Workbooks(workbook).Worksheets(sheet)
    v = ws.UsedRange.Value
    if v is None:
        return []
    if not isinstance(v, tuple):
        return [[v]]
    return [list(r) for r in v]


# ---- 設定・送信 ----
class Config:
    def __init__(self, path: str):
        cp = configparser.ConfigParser()
        if not cp.read(path, encoding="utf-8"):
            raise SystemExit(f"設定ファイルが見つかりません：{path}（rss_bridge.example.ini をコピーして作ってください）")
        self.url = cp.get("server", "url").rstrip("/")
        self.token = os.environ.get(cp.get("server", "token_env", fallback="ATJ_TOKEN"), "")
        self.interval = max(3, cp.getint("server", "interval_sec", fallback=5))
        self.workbook = cp.get("excel", "workbook")
        self.sheets: list[dict] = []
        for sec in cp.sections():
            if not sec.startswith("sheet:"):
                continue
            kind = cp.get(sec, "kind")
            if kind not in ("bars_1m", "bars_1d", "quotes"):
                raise SystemExit(f"[{sec}] kind は bars_1m / bars_1d / quotes のどれかにしてください")
            bt = cp.get(sec, "bar_time", fallback="")
            if kind == "bars_1m" and bt not in ("start", "end"):
                raise SystemExit(f"[{sec}] 1分足のシートでは bar_time を start か end にしてください（--check で確認できます）")
            self.sheets.append({"sheet": sec[6:], "kind": kind, "bar_time": bt,
                                "code": norm_code(cp.get(sec, "code", fallback="")) or None})
        if not self.sheets:
            raise SystemExit("[sheet:シート名] の設定がありません")


def collect(cfg: Config, reader=read_sheet, today: date | None = None, verbose: bool = False) -> dict:
    today = today or date.today()
    bars: list[dict] = []
    quotes: list[dict] = []
    names: dict[str, str] = {}
    for s in cfg.sheets:
        rows = reader(cfg.workbook, s["sheet"])
        if s["kind"] == "quotes":
            q, n, sk = parse_quotes(rows, today)
            quotes += q
        else:
            tf = "1m" if s["kind"] == "bars_1m" else "1d"
            q, n, sk = parse_bars(rows, tf, s["bar_time"], s["code"])
            bars += q
            if verbose and tf == "1m":
                print(f"  [{s['sheet']}] {bar_time_hint(q)}")
        names.update(n)
        if verbose:
            print(f"  [{s['sheet']}] 読み取り {len(q)}行・読めなかった行 {sk}")
    return {"bars": bars, "quotes": quotes, "stocks": [{"code": c, "name": n} for c, n in names.items()]}


def post(cfg: Config, payload: dict) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{cfg.url}/api/bridge/push", data=data, method="POST",
                                 headers={"Content-Type": "application/json"})
    if cfg.token:
        req.add_header("Authorization", f"Bearer {cfg.token}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


class Changes:
    """前回送った値と同じものは送らない（Excel が止まっているときに同じ値を送り続けない）。"""

    def __init__(self) -> None:
        self.sent: dict[tuple, tuple] = {}

    def diff(self, payload: dict) -> dict:
        out = {"bars": [], "quotes": [], "stocks": []}
        for b in payload["bars"]:
            k, v = ("b", b["code"], b["tf"], b["t"]), (b["o"], b["h"], b["l"], b["c"], b["v"], b["va"])
            if self.sent.get(k) != v:
                out["bars"].append(b)
        for q in payload["quotes"]:
            k, v = ("q", q["code"]), (q["price"], q["bid"], q["ask"], q["as_of"])
            if self.sent.get(k) != v:
                out["quotes"].append(q)
        for s in payload["stocks"]:
            k = ("s", s["code"])
            if self.sent.get(k) != (s["name"],):
                out["stocks"].append(s)
        return out

    def mark(self, payload: dict) -> None:
        for b in payload["bars"]:
            self.sent[("b", b["code"], b["tf"], b["t"])] = (b["o"], b["h"], b["l"], b["c"], b["v"], b["va"])
        for q in payload["quotes"]:
            self.sent[("q", q["code"])] = (q["price"], q["bid"], q["ask"], q["as_of"])
        for s in payload["stocks"]:
            self.sent[("s", s["code"])] = (s["name"],)


def main() -> None:
    ap = argparse.ArgumentParser(description="MARKETSPEED II RSS（Excel）の値を AI TRADE JAPAN に中継します")
    ap.add_argument("--config", default="rss_bridge.ini")
    ap.add_argument("--check", action="store_true", help="読み取りだけ行い、結果を表示する（送信しない）")
    ap.add_argument("--once", action="store_true", help="1回だけ送信して終わる")
    a = ap.parse_args()
    cfg = Config(a.config)
    if a.check:
        p = collect(cfg, verbose=True)
        print(f"合計：足 {len(p['bars'])}行・現在値 {len(p['quotes'])}件・銘柄名 {len(p['stocks'])}件（送信していません）")
        return
    changes = Changes()
    wait = cfg.interval
    print(f"中継を始めます（{cfg.interval}秒ごと・送信先 {cfg.url}）。止めるときは Ctrl+C")
    while True:
        try:
            payload = changes.diff(collect(cfg))
            if payload["bars"] or payload["quotes"] or payload["stocks"]:
                r = post(cfg, payload)
                changes.mark(payload)
                rej = sum(x["count"] for x in r.get("rejected", []))
                print(f"{datetime.now():%H:%M:%S} 送信：足 新規{r['saved']}・更新{r['updated']}・現在値{r['quotes']}"
                      + (f"・受け付けられなかった行 {rej}（{r['rejected'][0]['reason']}）" if rej else ""))
            wait = cfg.interval
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:200]
            print(f"{datetime.now():%H:%M:%S} サーバーが受け付けませんでした（{e.code}）：{detail}", file=sys.stderr)
            wait = min(wait * 2, 300)
        except Exception as e:  # Excel が閉じている・通信できないなど。少し待って再試行する
            print(f"{datetime.now():%H:%M:%S} エラー：{e}", file=sys.stderr)
            wait = min(wait * 2, 300)
        if a.once:
            return
        _time.sleep(wait)


if __name__ == "__main__":
    main()
