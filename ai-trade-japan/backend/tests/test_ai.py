import json
from types import SimpleNamespace

from app.ai.llm import Explainer
from app.ai.validate import check_texts


def analysis():
    return {
        "code": "7203", "name": "トヨタ自動車", "market": "プライム", "label": "候補", "mode": "cautious",
        "features": {"price": 3000.0, "change_pct": 1.69, "vwap": 2985.0, "m5_rsi": 60.0, "m5_vol_ratio": 1.8,
                     "m5_atr": 10.0, "as_of": "2026-12-08T10:00:00+09:00"},
        "blocked_by_risk": [],
        "best": {"direction": "buy", "score": 78, "reasons": ["株価 3,000 が VWAP 2,985 の上にあります"],
                 "triggers": [], "gates": [{"key": "rsi", "label": "RSI が過熱していない", "passed": True}],
                 "components": [{"key": "trend", "name": "トレンド・移動平均", "score": 16.0, "max": 20}],
                 "plan": {"entry_low": 2999.0, "entry_high": 3001.0, "take_profit": 3021.0, "stop_loss": 2989.5,
                          "tp_basis": "リスク幅の2倍", "sl_basis": "直近の安値", "shares": 300,
                          "capital_needed": 900000.0, "expected_profit": 6000.0, "expected_loss": 3300.0,
                          "rr_net": 1.8, "problems": [], "notes": []}},
    }


class FakeClient:
    def __init__(self, payload, stop="end_turn"):
        self.payload, self.stop = payload, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(stop_reason=self.stop,
                               content=[SimpleNamespace(type="text", text=json.dumps(self.payload, ensure_ascii=False))])


def test_valid_llm_output_is_used():
    c = FakeClient({"summary": "VWAP 2,985 の上で推移し、スコアは 78 点の候補です。",
                    "points": ["15分足の移動平均が上向きです", "出来高倍率は 1.8 倍です"],
                    "risks": ["損切 2,989.5 を割れたら手仕舞いが前提です"]})
    r = Explainer(None, "claude-opus-5-5", client=c).explain(analysis())
    assert r.source == "llm"
    kw = c.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["fallbacks"] == "default"


def test_invented_number_is_rejected():
    c = FakeClient({"summary": "目標株価は 3,500 円です", "points": ["上昇余地があります"], "risks": []})
    r = Explainer(None, "m", client=c).explain(analysis())
    assert r.source == "template" and "合わない" in r.note


def test_forbidden_words_and_direction_conflict():
    assert check_texts(["必ず上がります"], {}, "buy")
    assert check_texts(["売り候補です"], {}, "buy")
    assert not check_texts(["5分足の MACD が上向き"], {}, "buy")


def test_refusal_and_bad_schema_fall_back():
    assert Explainer(None, "m", client=FakeClient({}, stop="refusal")).explain(analysis()).source == "template"
    assert Explainer(None, "m", client=FakeClient({"summary": ""})).explain(analysis()).source == "template"


def test_no_key_uses_template():
    r = Explainer(None, "m").explain(analysis())
    assert r.source == "template" and "トヨタ自動車" in r.content["summary"]
