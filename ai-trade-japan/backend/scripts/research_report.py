"""研究エンジンを実行して、結果を Markdown の報告書にする。

使い方（backend で）:
  python -m scripts.research_report --out ../docs/RESEARCH_RESULTS.md            # サンプルで実行
  python -m scripts.research_report --json result.json --out ../docs/RESEARCH_RESULTS.md  # 保存済みの結果から
本番の設定は変えない（承認は画面から行う）。
"""
from __future__ import annotations

import argparse
import json
from datetime import date

from app.research.dataset import HORIZON_LABELS


def f(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


def p(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def to_markdown(rep: dict) -> str:
    L = ["# 研究エンジンの結果（予測モデルの検証）", ""]
    L.append(f"- 提供元：{rep['provider_label']}（データの種類：{'サンプル' if rep['data_kind'] == 'sample' else '実データ'}）")
    di, dd = rep.get("dataset_intraday"), rep.get("dataset_daily")
    if di:
        L.append(f"- 日中データ：{di['from']}〜{di['to']}、{di['codes']}銘柄、{di['rows']}行（5分足を15分ごとに間引き）")
    if dd:
        L.append(f"- 日次データ：{dd['from']}〜{dd['to']}、{dd['codes']}銘柄、{dd['rows']}行")
    L.append(f"- 実行時間：{rep['elapsed_sec']}秒")
    L += [""] + [f"> {d}" for d in rep["disclaimers"]] + [""]
    L += ["## 1. 予測期間 × 候補（最終評価期間＝学習・選択に使っていない期間）", "",
          "| 予測期間 | 候補 | AUC | 的中率 | 上昇の割合 | Brier | ECE | 期待値/回（コスト後） | PF | 取引数 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rep["summary"]:
        L.append(f"| {r['label']} | {r['candidate']}{' ★' if r['proposed'] else ''} | {f(r['auc'])} | {p(r['hit'])} | "
                 f"{p(r['base_up'])} | {f(r['brier'])} | {f(r['ece'])} | "
                 f"{'—' if r['expectancy'] is None else f'{r['expectancy'] * 100:.3f}%'} | {f(r['pf'], 2)} | {r['trades']} |")
    L += ["", "★＝提案（採用はユーザーの承認が必要）。コストは往復0.10%。期待値は1回1単位の対数収益率の平均。", ""]
    L += ["## 2. 予測期間ごとの判定", ""]
    for h, x in rep["horizons"].items():
        L.append(f"### {HORIZON_LABELS.get(h, h)}")
        if x.get("error"):
            L += [f"- {x['error']}", ""]
            continue
        s = x["selection"]
        L.append(f"- 開発期間 {x['periods']['dev'][0]}〜{x['periods']['dev'][1]}（{x['n']['dev']}行）、"
                 f"最終評価期間 {x['periods']['holdout'][0]}〜{x['periods']['holdout'][1]}（{x['n']['holdout']}行）")
        L.append(f"- 開発期間で選ばれた候補：{s['chosen']}（{s['reason']}）")
        L.append(f"- 提案：**{s['proposed']}** — {s['note']}")
        if x.get("auc_ci"):
            L.append(f"- AUC の補正つき信頼区間：" + "、".join(f"{k} {v}" for k, v in x["auc_ci"].items()))
        ex = x.get("existing_comparison")
        if ex:
            L.append(f"- 既存の100点スコアとの比較（同じ{ex['n']}時点）：既存 AUC {f(ex['existing']['auc'])}・的中 {p(ex['existing']['hit'])}"
                     f" ／ 新 AUC {f(ex['new']['auc'])}・的中 {p(ex['new']['hit'])}")
        if x.get("range"):
            L.append(f"- 予想範囲の実際の的中：68%帯 {p(x['range']['coverage68'])}、95%帯 {p(x['range']['coverage95'])}")
        rg = x.get("regression") or {}
        L.append(f"- 予測収益率：RMSE {f(rg.get('rmse'), 4)}（変化なし予測 {f(rg.get('rmse_zero'), 4)}）、順位相関 {f(rg.get('ic'))}")
        hold = x["holdout"].get(s["proposed"], {})
        tr, trl = hold.get("trade", {}), hold.get("trade_with_latency", {})
        L.append(f"- 取引シミュレーション（提案モデル）：{tr.get('trades')}回、勝率 {p(tr.get('win_rate'))}、PF {f(tr.get('profit_factor'), 2)}、"
                 f"最大DD {f(tr.get('max_dd'), 3)}、遅延コスト込みの期待値 {f(trl.get('expectancy'), 4)}")
        for title, key in (("トレンド", "trend"), ("ボラティリティ", "volatility")):
            L.append(f"- 局面別（{title}）：" + "、".join(f"{g['key']} AUC {f(g['auc'])}（{g['n']}行）" for g in x["by_regime"][key]))
        L.append("- 業種別：" + "、".join(f"{g['key']} {f(g['auc'])}" for g in x["by_sector"]))
        L.append("- 単独の順位相関（IC）上位：" + "、".join(f"{u['feature']} {f(u['ic'])}{'' if u['stable'] else '（不安定）'}"
                                                 for u in x["univariate"][:6]))
        if x.get("importance"):
            L.append("- 提案モデルの重要度上位：" + "、".join(f"{i['feature']} {f(i['value'])}" for i in x["importance"][:6]))
        if x.get("aitj_weights_fitted"):
            L.append("- 推定した AITJ の重み：" + "、".join(f"{k} {v}" for k, v in x["aitj_weights_fitted"].items()))
        L.append(f"- 相関 0.9 以上の特徴量の組：{len(x['redundant_pairs'])}組（例："
                 + "、".join(f"{q['a']}/{q['b']}" for q in x["redundant_pairs"][:3]) + "）")
        L.append("")
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--end")
    a = ap.parse_args()
    if a.json:
        rep = json.load(open(a.json))
    else:
        from app.core.settings_model import Settings
        from app.data.providers.sample import SampleProvider
        from app.research.engine import ResearchParams, run_research
        prm = ResearchParams(end=date.fromisoformat(a.end) if a.end else None)
        rep = run_research(SampleProvider(), prm, Settings(), progress=print)
    open(a.out, "w").write(to_markdown(rep))


if __name__ == "__main__":
    main()
