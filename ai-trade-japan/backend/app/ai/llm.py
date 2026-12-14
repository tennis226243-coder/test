"""Claude API による説明文の生成。

- 数値（スコア・価格・株数）はプログラムが計算済み。LLM は説明だけを書く。
- 出力は JSON スキーマで受け取り、app.ai.validate で検証する。
- キー未設定・通信失敗・拒否・検証不合格のときはテンプレート文を返す（source="template"）。
"""
from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import anthropic

from app.ai import templates
from app.ai.validate import check_texts, parse_explanation, parse_review
from app.core.review import template_narrative

log = logging.getLogger(__name__)

EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "points", "risks"],
    "additionalProperties": False,
}
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {"narrative": {"type": "string"}},
    "required": ["narrative"],
    "additionalProperties": False,
}

EXPLAIN_SYSTEM = """あなたは日本株デイトレードの分析結果を、個人投資家向けに日本語で説明する担当です。
与えられる JSON は、プログラムが計算済みの値です。次を守ってください。
- 数値は JSON にある値だけを使い、新しい数値・価格・確率を作らない。
- 判定（強い候補・候補・様子見）と方向（buy=買い, sell=売り）を変えない。
- 「必ず」「確実」「絶対」などの断定や、利益の保証をしない。
- summary は120文字以内、points は根拠を3〜5個（各80文字以内）、risks は注意点を1〜3個（各80文字以内）。
- 投資助言ではなく、判断材料の説明として書く。"""

REVIEW_SYSTEM = """あなたは日本株デイトレードの取引記録の集計結果を、本人の振り返り用に日本語でまとめる担当です。
与えられる JSON はプログラムが集計済みの値です。数値は JSON にある値だけを使い、新しい数値を作らないでください。
勝ちパターン・負けパターン・モード別の成績・エントリー精度・利確と損切のタイミングについて、
400文字以内で事実に基づいて書いてください。設定の変更は提案一覧として別に示されるので、本文では断定しないでください。"""


@dataclass
class LlmResult:
    content: dict
    source: str  # llm / template
    note: str = ""


class Explainer:
    def __init__(self, api_key: str | None, model: str, enabled: bool = True,
                 client: anthropic.Anthropic | None = None, usage_sink: Callable[[dict], None] | None = None):
        self.model = model
        self._usage_sink = usage_sink
        self.enabled = enabled and (api_key is not None or client is not None)
        self._client = client or (anthropic.Anthropic(api_key=api_key, timeout=40.0, max_retries=1)
                                  if self.enabled else None)

    def _record(self, purpose: str, started: float, ok: bool, error: str | None, resp=None) -> None:
        if self._usage_sink is None:
            return
        usage = getattr(resp, "usage", None)
        self._usage_sink({
            "purpose": purpose, "model": str(getattr(resp, "model", None) or self.model), "ok": ok, "error": error,
            "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
            "latency_ms": int((time.monotonic() - started) * 1000),
        })

    def _call(self, system: str, payload: dict, schema: dict, purpose: str = "explain") -> dict | None:
        assert self._client is not None
        started = time.monotonic()
        data = self._call_inner(system, payload, schema, purpose, started)
        return data

    def _call_inner(self, system: str, payload: dict, schema: dict, purpose: str, started: float) -> dict | None:
        assert self._client is not None
        try:
            resp = self._client.beta.messages.create(
                model=self.model,
                max_tokens=4000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=system,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)}],
            )
        except anthropic.AuthenticationError:
            log.warning("Anthropic API キーが無効です")  # キーそのものはログに出さない
            self._record(purpose, started, False, "auth")
            return None
        except anthropic.RateLimitError:
            log.warning("Anthropic API の利用上限に達しました")
            self._record(purpose, started, False, "rate_limit")
            return None
        except anthropic.APITimeoutError:
            log.warning("Anthropic API の応答がありません（タイムアウト）")
            self._record(purpose, started, False, "timeout")
            return None
        except anthropic.APIStatusError as e:
            log.warning("Anthropic API エラー: %s", e.status_code)
            self._record(purpose, started, False, f"status_{e.status_code}")
            return None
        except anthropic.APIConnectionError:
            log.warning("Anthropic API に接続できません")
            self._record(purpose, started, False, "connection")
            return None
        if resp.stop_reason in ("refusal", "max_tokens"):
            log.warning("LLM の応答を使えません: %s", resp.stop_reason)
            self._record(purpose, started, False, str(resp.stop_reason), resp)
            return None
        text = next((b.text for b in resp.content if b.type == "text"), None)
        data = None
        if text is not None:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = None
        ok = isinstance(data, dict)
        self._record(purpose, started, ok, None if ok else "bad_json", resp)
        return data if ok else None

    def explain(self, analysis: dict) -> LlmResult:
        fallback = templates.explanation(analysis)
        if not self.enabled:
            return LlmResult(fallback, "template", "AI（LLM）の API キーが未設定のため、定型文で表示しています")
        facts = _facts(analysis)
        raw = self._call(EXPLAIN_SYSTEM, facts, EXPLAIN_SCHEMA)
        if raw is None:
            return LlmResult(fallback, "template", "AI の応答を取得できなかったため、定型文で表示しています")
        parsed = parse_explanation(raw)
        if parsed is None:
            return LlmResult(fallback, "template", "AI の応答が形式に合わなかったため、定型文で表示しています")
        problems = check_texts(parsed.texts(), facts, analysis["best"]["direction"])
        if problems:
            log.info("LLM 出力を不採用: %s", problems)
            return LlmResult(fallback, "template", "AI の応答に計算結果と合わない内容があったため、定型文で表示しています")
        return LlmResult(parsed.model_dump(), "llm")

    def review(self, stats: dict) -> LlmResult:
        fallback = {"narrative": template_narrative(stats)}
        if not self.enabled or stats.get("n", 0) == 0:
            return LlmResult(fallback, "template")
        raw = self._call(REVIEW_SYSTEM, stats, REVIEW_SCHEMA, "review")
        parsed = parse_review(raw) if raw else None
        if parsed is None or check_texts(parsed.texts(), stats):
            return LlmResult(fallback, "template", "AI の応答を使えなかったため、定型文で表示しています")
        return LlmResult(parsed.model_dump(), "llm")


def _facts(a: dict) -> dict:
    """LLM に渡す事実（計算済みの値）。"""
    b = a["best"]
    f = a["features"]
    p = b["plan"]
    return {
        "銘柄": f"{a['name']}（{a['code']}）", "市場": a["market"], "判定": a["label"],
        "方向": b["direction"], "AIスコア": b["score"],
        "スコア内訳": {c["name"]: f"{c['score']}/{c['max']}" for c in b["components"]},
        "根拠": b["reasons"], "きっかけ": [t["name"] for t in b["triggers"]],
        "満たしていない条件": [g["label"] for g in b["gates"] if not g["passed"]] + a.get("blocked_by_risk", []),
        "現在値": f["price"], "前日比%": round(f["change_pct"], 2), "VWAP": _r(f["vwap"]),
        "RSI": _r(f["m5_rsi"]), "出来高倍率": _r(f["m5_vol_ratio"], 2), "ATR": _r(f["m5_atr"]),
        "エントリー": [p["entry_low"], p["entry_high"]], "利確": p["take_profit"], "損切": p["stop_loss"],
        "利確の根拠": p["tp_basis"], "損切の根拠": p["sl_basis"], "推奨株数": p["shares"],
        "必要資金": round(p["capital_needed"]), "想定利益": p["expected_profit"], "想定損失": p["expected_loss"],
        "リスクリワード": p["rr_net"], "計画の問題": p["problems"], "注意": p["notes"],
    }


def _r(x, n: int = 1):
    return None if x is None else round(x, n)
