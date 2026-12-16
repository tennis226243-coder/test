# 株価の予想レンジ計算 — 根幹仕様（HTML / JavaScript 実装用）

この文書は、日々の終値を利用者が入力し、その銘柄の「この先 k 営業日後の終値がおよそ入る範囲」をブラウザだけで計算する HTML ページを作るための仕様である。計算式・定数・検証方法・テスト値を、この文書だけで実装できるように定める。元になっているのは AI TRADE JAPAN の予想レンジ（`backend/app/core/forecast.py`、5分足版）で、それを日足に移したものである。

## 0. 守ること（実装者への必須条件）

- 株価そのものを当てるものではない。出すのは「範囲（68%・95%）」と、目安の中心線である。画面に「統計的な目安で、将来の株価を保証しない」と必ず表示する。
- 計算はブラウザの中だけで行う。入力された株価を外部に送信しない。外部ライブラリは使わない。
- 条件を満たさないときは予測を出さず、理由を表示する。足りない値を推測で埋めない。
- 入力した最後の日付を「○月○日の終値からの予測」と常に表示する。リアルタイムの予測と表示しない。
- 的中率（後述の検証結果）を予測と一緒に必ず表示する。的中率が出せないときは「検証数が足りない」と表示する。
- 自動発注・売買の指示はしない（「買い」「売り」の推奨を出さない）。
- 下の定数・式を勝手に変えない。変える場合は仕様の改訂として扱う。

## 1. 入力

| 項目 | 内容 |
| --- | --- |
| 日付 | `YYYY-MM-DD`（`YYYY/MM/DD` も受け付けて変換してよい） |
| 終値 | 正の数（円）。株式分割などは調整済みの値を入れてもらう |
| 予測する日数 H | 1〜20 の整数（画面の選択肢は 5・10・20 営業日） |

入力方法は、1行に「日付,終値」を並べたテキストの貼り付け、または同じ形式の CSV ファイル。見出し行（`date,close` や `日付,終値`）は読み飛ばす。

### 入力チェック（計算の前に行う）

1. 日付が読めない行、終値が数でない・0 以下の行 → エラー。行番号を示し、計算しない。
2. 同じ日付が2回ある → エラー。
3. 土曜・日曜の日付がある → エラー。
4. 日付の古い順に並べ替える（入力順は問わない）。
5. 隣り合う日付の間隔が 5 日を超える → 計算はするが「入力が抜けている可能性があります」と注意を出す。
6. 行数が 21 未満 → 予測しない（2章の `available: false`）。

## 2. 定数

| 名前 | 値 | 意味 |
| --- | --- | --- |
| MIN_RETURNS | 20 | 計算に必要な収益率の最小数（＝終値 21 日分） |
| LOOKBACK | 120 | σ に使う直近の収益率の数（それより古いものは使わない） |
| DRIFT_WINDOW | 12 | 向き μ に使う直近の収益率の数 |
| DRIFT_DECAY | 0.8 | 向きを1日ごとに弱める倍率 |
| Z68 / Z95 | 1.0 / 1.96 | 幅の倍率の下限（正規分布の 68%・95%） |
| MIN_ERRORS | 30 | 幅の倍率を実績で補正するのに必要な検証数 |

## 3. 計算式

終値を古い順に P[0], P[1], …, P[n−1] とする。

### 3.1 対数収益率

r[i] = ln(P[i] ÷ P[i−1])　（i = 1 … n−1。配列としては r の長さは n−1）

日足版では、土日・祝日・夜をまたぐ値動きもそのまま1日分の収益率として使う。

### 3.2 値動きの大きさ σ と向き μ（関数 params）

- σ = 直近 min(長さ, 120) 個の r の**標本標準偏差**（n−1 で割る）
- μ = 0.5 × （直近 min(長さ, 12) 個の r の平均）
- μ を [−0.5σ, +0.5σ] の範囲に切り詰める

σ が 0（または計算不能）のときは予測しない。

### 3.3 中心線と範囲（関数 band）

起点の株価 P0、k 日後について：

- D_k = μ × (0.8¹ + 0.8² + … + 0.8^k)　＝ 4μ(1 − 0.8^k)。k が大きくても 4μ（最大 2σ）を超えない
- 中心_k = P0 × exp(D_k)
- 68% の範囲 = P0 × exp(D_k ± z68 × σ × √k)
- 95% の範囲 = P0 × exp(D_k ± z95 × σ × √k)

対数で足し引きしてから exp で戻すので、範囲は中心に対して上側がやや広い（非対称）。これは正しい動作である。

### 3.4 幅の倍率 z の補正（関数 widths）

過去の予測の外れ方を「標準化誤差」e として集める（4章）。

- e の数が 30 未満 → z68 = 1.0、z95 = 1.96
- 30 以上 → z68 = max(1.0, |e| の 68% 分位点)、z95 = max(1.96, |e| の 95% 分位点, z68)

分位点は**線形補間**で求める（並べ替えた配列 s、位置 pos = (長さ−1) × q、s[⌊pos⌋] と s[⌈pos⌉] の間を補間。NumPy の既定と同じ）。幅は正規分布の値より狭くしない。

## 4. 検証（的中率）と誤差の集め方

予測のたびに、入力された終値の過去の各時点で同じ計算を試し、H 日後の実際の終値が範囲に入ったかを数える。**その時点より後のデータは一切使わない**（先読み禁止）。

i = 0, 1, …, n−1−H の各時点について：

1. past = r の先頭 i 個（P[0]…P[i] から作れる収益率）。past が 20 個未満なら飛ばす。
2. past から params で σ_i, μ_i を求める。σ_i が 0 以下なら飛ばす。
3. z を、これまでに集めた誤差のうち「答えが出た位置 j ≤ i」のものだけから widths で求める。
4. P[i] を起点に、k = H で band を計算する。実際の値 t = P[i+H]。
5. 数える：
    - 検証数 +1
    - 68% 範囲に t が入れば（境界を含む）68% 的中 +1、95% も同様
    - 中心が P[i] から 1e−9 より大きく動き、かつ t ≠ P[i] のとき：方向の検証数 +1、(中心 > P[i]) と (t > P[i]) が一致すれば方向的中 +1
6. 誤差 e = (ln t − ln 中心) ÷ (σ_i × √H) を「答えが出た位置 i+H」と一緒に記録する。

最後に、記録したすべての e から widths で z を決め、最新の終値 P[n−1] を起点に k = 1 … H の範囲を計算する（σ・μ は r 全体から params で求める）。

的中率は百分率で小数1桁に丸める。検証数が 0 のときは null（「検証数が足りない」と表示）。

## 5. 予測する日付

最後の入力日の翌日から、土日を飛ばして H 日分の日付を振る。祝日は飛ばさない（営業日数の目安であり、祝日の分だけ実際の日付は後ろにずれる）。画面に「土日以外を1日として数えた目安の日付です」と書く。

## 6. 出力（関数 forecastDaily の戻り値）

| 項目 | 内容 |
| --- | --- |
| available | 予測したか（false のときは reason に理由） |
| base_date / base_price | 起点の日付と終値 |
| sigma_pct / drift_pct | σ・μ（1日あたり、%、小数4桁） |
| returns_used | σ に使った収益率の数（最大 120） |
| z68 / z95 | 使った幅の倍率（小数4桁） |
| calibration | samples, within68_pct, within95_pct, direction_samples, direction_hit_pct |
| points[] | k, date, center, lo68, hi68, lo95, hi95（円、小数2桁） |
| notes[] | 検証数が 30 未満のとき「過去の検証がまだ少ないため、幅は正規分布の仮定のままです（実際より狭い可能性があります）」 |

丸めは表示と比較のためだけに行い、計算の途中では丸めない。

## 7. 画面に出すもの（最低限）

- 起点：「○月○日の終値 ○○円からの予測（入力データに基づく）」
- グラフ：入力した直近の終値（最大60日）の線、その先に中心線と 68%（濃い帯）・95%（薄い帯）の範囲
- 表：k 日後ごとの日付・中心・68% の範囲・95% の範囲
- 的中率：「過去 ○回の検証で、68% の範囲に ○%、95% の範囲に ○% が入りました。上下の向きの的中率は ○%」
- 注記（notes）と入力チェックの注意
- 免責：「直近の値動きの大きさから計算した統計的な目安で、将来の株価を保証するものではありません。決算や急なニュースは反映できません。売買はご自身の判断で行ってください。」

## 8. テスト値（実装が正しいかの確認）

下の値は、この仕様の参照実装（Python と、9章の JavaScript の両方）で計算し、両者が一致することを確認したものである。テストでは、表示用に丸めた値が完全に一致することを確かめる。

### テスト1：80 日分・H = 5（z は下限のまま）

日付：2026-08-03 から土日を除いた 80 日（最後は 2026-11-20）。終値（古い順）：

```
2538.2,2543.1,2549.0,2616.8,2499.6,2478.3,2479.2,2394.8,2488.2,2527.8,2523.6,2635.5,2568.6,2521.3,2537.8,2421.4,2455.5,2509.5,2484.6,2610.7,2612.3,2558.6,2601.5,2484.6,2454.5,2506.1,2453.8,2556.8,2620.4,2574.6,2646.7,2567.0,2486.0,2527.4,2451.0,2500.0,2599.4,2565.3,2655.2,2642.2,2537.9,2570.6,2485.9,2465.6,2568.4,2541.0,2624.3,2685.8,2590.3,2620.9,2554.1,2468.8,2548.5,2520.7,2569.4,2686.4,2624.1,2657.7,2637.1,2510.3,2553.1,2522.9,2516.2,2652.0,2630.7,2664.4,2707.9,2577.0,2583.1,2557.3,2489.5,2604.7,2616.4,2638.2,2741.9,2646.3,2626.7,2619.9,2503.6,2569.4
```

期待値：sigma_pct = 2.7448、drift_pct = −0.0123、returns_used = 79、z68 = 1.0、z95 = 1.96、calibration = {samples: 55, within68_pct: 80.0, within95_pct: 100.0, direction_samples: 55, direction_hit_pct: 14.5}

| k | date | center | lo68 | hi68 | lo95 | hi95 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 2026-11-23 | 2569.15 | 2499.59 | 2640.64 | 2434.58 | 2711.15 |
| 3 | 2026-11-25 | 2568.78 | 2449.52 | 2693.86 | 2340.23 | 2819.65 |
| 5 | 2026-11-27 | 2568.55 | 2415.64 | 2731.13 | 2277.42 | 2896.89 |

（2026-11-23 は祝日だが、5章のとおり日付に含める。）

### テスト2：70 日分・H = 5（z が実績で補正される）

日付：2026-07-01 から土日を除いた 70 日。終値（古い順）：

```
1004.0,1013.3,1012.0,1016.2,1025.5,1024.2,1028.5,1069.5,1068.1,1072.7,1082.4,1080.9,1085.7,1095.5,1093.9,1098.8,1108.7,1107.1,1112.2,1122.1,1154.5,1159.9,1170.2,1168.4,1174.0,1184.3,1182.4,1188.2,1198.6,1196.6,1202.6,1213.0,1211.0,1254.3,1265.1,1262.9,1269.5,1280.3,1278.1,1284.9,1295.8,1293.5,1300.5,1311.4,1309.1,1316.3,1367.6,1365.2,1372.8,1384.1,1381.6,1389.5,1400.8,1398.2,1406.3,1417.7,1415.0,1423.4,1434.8,1475.7,1484.5,1496.3,1493.4,1502.5,1514.3,1511.4,1520.7,1532.6,1529.6,1539.2
```

期待値：sigma_pct = 0.8883、drift_pct = 0.3259、z68 = 1.7279、z95 = 2.3584、calibration = {samples: 45, within68_pct: 66.7, within95_pct: 84.4, direction_samples: 45, direction_hit_pct: 100.0}

| k | date | center | lo68 | hi68 | lo95 | hi95 |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 2026-10-07 | 1543.22 | 1519.71 | 1567.09 | 1511.22 | 1575.89 |
| 5 | 2026-10-13 | 1552.75 | 1500.36 | 1606.97 | 1481.69 | 1627.22 |

### テスト3：データ不足

- テスト1の先頭 20 日分 → available = false、理由「終値が足りません（21営業日分以上が必要、入力は20日分）」
- テスト1の先頭 21 日分・H = 5 → available = true、sigma_pct = 2.7242、calibration.samples = 0（的中率は null）、notes に「過去の検証がまだ少ない…」が入る。k = 1 の center = 2616.54

## 9. 参照実装（JavaScript）

この実装は 8章のテスト値をすべて満たす。入力チェック（1章）と画面（7章）は含まないので、別に作る。

```javascript
// 予想レンジ（日足入力版）の参照実装。ブラウザでもそのまま動く（外部ライブラリなし）。
const C = { MIN_RETURNS: 20, LOOKBACK: 120, DRIFT_WINDOW: 12, DRIFT_DECAY: 0.8, Z68: 1.0, Z95: 1.96, MIN_ERRORS: 30 };

function mean(a) { return a.reduce((s, x) => s + x, 0) / a.length; }
function stdSample(a) { // 標本標準偏差（n-1 で割る）
  const m = mean(a);
  return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1));
}
function quantile(values, q) { // 線形補間（NumPy の既定と同じ）
  const s = [...values].sort((x, y) => x - y);
  const pos = (s.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
  return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}
function params(r) {
  const sigma = stdSample(r.slice(-C.LOOKBACK));
  let mu = mean(r.slice(-C.DRIFT_WINDOW)) * 0.5;
  mu = Math.max(-0.5 * sigma, Math.min(0.5 * sigma, mu));
  return { sigma, mu };
}
function band(p, sigma, mu, k, z68, z95) {
  let d = 0;
  for (let i = 1; i <= k; i++) d += mu * C.DRIFT_DECAY ** i;
  const w = sigma * Math.sqrt(k), c = Math.log(p) + d;
  return { center: Math.exp(c), lo68: Math.exp(c - z68 * w), hi68: Math.exp(c + z68 * w),
           lo95: Math.exp(c - z95 * w), hi95: Math.exp(c + z95 * w) };
}
function widths(errors) {
  if (errors.length < C.MIN_ERRORS) return { z68: C.Z68, z95: C.Z95 };
  const a = errors.map(Math.abs);
  const z68 = Math.max(C.Z68, quantile(a, 0.68));
  return { z68, z95: Math.max(C.Z95, quantile(a, 0.95), z68) };
}
function nextWeekdays(isoDate, n) { // 土日だけ飛ばす（祝日は数える）
  const out = []; const d = new Date(isoDate + "T00:00:00Z");
  while (out.length < n) {
    d.setUTCDate(d.getUTCDate() + 1);
    const w = d.getUTCDay();
    if (w !== 0 && w !== 6) out.push(d.toISOString().slice(0, 10));
  }
  return out;
}
const round2 = (x) => Math.round(x * 100) / 100;
const pct = (a, b) => (b ? Math.round((a / b) * 1000) / 10 : null);

/** rows: [{date:"YYYY-MM-DD", close:number}]（検証済み・古い順）、H: 予測する営業日数（1〜20） */
function forecastDaily(rows, H) {
  const closes = rows.map((x) => x.close), n = closes.length;
  const r = [];
  for (let i = 1; i < n; i++) r.push(Math.log(closes[i] / closes[i - 1]));
  if (r.length < C.MIN_RETURNS) return { available: false, reason: `終値が足りません（${C.MIN_RETURNS + 1}営業日分以上が必要、入力は${n}日分）` };
  const { sigma, mu } = params(r);
  if (!(sigma > 0)) return { available: false, reason: "値動きがないため予測できません" };

  // 検証：各時点 i で、i までに分かっていたことだけを使い、H 日後の実際の終値が幅に入ったかを数える
  let samples = 0, w68 = 0, w95 = 0, ds = 0, dh = 0; const done = []; // [答えが出た位置, 標準化誤差]
  for (let i = 0; i < n - H; i++) {
    const past = r.slice(0, i); // closes[0..i] から作れる収益率
    if (past.length < C.MIN_RETURNS) continue;
    const p = params(past);
    if (!(p.sigma > 0)) continue;
    const z = widths(done.filter(([j]) => j <= i).map(([, e]) => e));
    const b = band(closes[i], p.sigma, p.mu, H, z.z68, z.z95), t = closes[i + H];
    samples++; if (b.lo68 <= t && t <= b.hi68) w68++; if (b.lo95 <= t && t <= b.hi95) w95++;
    if (Math.abs(b.center - closes[i]) > 1e-9 && t !== closes[i]) { ds++; if ((b.center > closes[i]) === (t > closes[i])) dh++; }
    done.push([i + H, (Math.log(t) - Math.log(b.center)) / (p.sigma * Math.sqrt(H))]);
  }
  const errors = done.map(([, e]) => e), z = widths(errors);
  const dates = nextWeekdays(rows[n - 1].date, H), last = closes[n - 1];
  const points = dates.map((date, idx) => {
    const b = band(last, sigma, mu, idx + 1, z.z68, z.z95);
    return { k: idx + 1, date, center: round2(b.center), lo68: round2(b.lo68), hi68: round2(b.hi68), lo95: round2(b.lo95), hi95: round2(b.hi95) };
  });
  const notes = [];
  if (errors.length < C.MIN_ERRORS) notes.push("過去の検証がまだ少ないため、幅は正規分布の仮定のままです（実際より狭い可能性があります）");
  return { available: true, base_date: rows[n - 1].date, base_price: last,
    sigma_pct: Math.round(sigma * 1e6) / 1e4, drift_pct: Math.round(mu * 1e6) / 1e4,
    returns_used: Math.min(r.length, C.LOOKBACK), z68: Math.round(z.z68 * 1e4) / 1e4, z95: Math.round(z.z95 * 1e4) / 1e4,
    calibration: { samples, within68_pct: pct(w68, samples), within95_pct: pct(w95, samples), direction_samples: ds, direction_hit_pct: pct(dh, ds) },
    points, notes };
}
if (typeof module !== "undefined") module.exports = { forecastDaily, quantile };
```

## 10. 限界（画面の説明にも使う）

- 幅は「過去の値動きの大きさが続く」という仮定に立つ。決算・ニュース・相場全体の急変で値動きが大きくなると外れる。
- 中心線の向きは直近の値動きを弱めただけで、上下の向きの的中率は 5 割前後になることが多い。向きではなく幅を見るためのものである。
- 的中率は入力した期間の実績であり、入力が短いと大きくぶれる。将来の的中を保証しない。
