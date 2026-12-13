// バックエンド API の応答の型

export type Mode = "cautious" | "aggressive";
export type Direction = "buy" | "sell";
export type Label = "強い候補" | "候補" | "様子見";
/** 全体のデータ状態 */
export type DataState = "realtime" | "delayed" | "daily" | "eod_minute" | "sample" | "stale" | "error" | "none";
/** 銘柄ごとのデータ状態（全体の状態に加えて、不整合・不足がある） */
export type StockState = DataState | "invalid" | "insufficient";
export type Timeframe = "1m" | "3m" | "5m" | "15m" | "30m" | "1d";

export interface DataStatus {
  state: DataState;
  as_of: string | null;
  provider: string;
  message: string;
  phase: "pre" | "open" | "lunch" | "closed";
  now: string;
  sample?: boolean;
  fetched_at?: string | null;
}

export interface QualityIssue {
  level: "invalid" | "warning" | "info";
  code: string;
  message: string;
}

/** 銘柄ごとのデータ品質 */
export interface StockQuality {
  state: StockState;
  kind: string;
  source: string | null;
  source_label: string;
  fetched_at: string | null;
  as_of: string | null;
  from_previous: boolean;
  issues: QualityIssue[];
  message: string;
  /** データの種類の表示名（リアルタイム・遅延データ・日次更新の分足データ・日足データ・サンプルデータ） */
  kind_label?: string | null;
  /** 対象日（取得日時 fetched_at とは別） */
  daily_target_date?: string | null;
  minute_target_date?: string | null;
  /** 日次更新データで、提供元が更新済みのはずの日付 */
  expected_date?: string | null;
  usage?: string | null;
  /** 取引中のリアルタイム判定に使えるか */
  realtime_judgement?: boolean;
}

/** 提供元のデータの種類ごとの用途 */
export interface SourceRole {
  kind: string;
  label: string;
  usage: string;
  realtime_judgement: boolean;
}

/** 更新結果（提供元 × データの種類ごと） */
export interface DataKindResult extends SourceRole {
  source: string;
  source_label: string;
  status: "updated" | "not_updated" | "failed";
  message: string;
  target_date: string | null;
  expected_date: string;
  fetched_at: string;
}

export interface RefreshSourceSummary {
  name: string;
  label: string;
  kind: string;
  ok: number;
  failed: number;
  invalid: number;
  aborted?: string | null;
  errors: { message: string; count: number }[];
}

export interface RefreshSummary {
  run_id: number;
  trigger: "manual" | "auto";
  status: RefreshStatus;
  message: string;
  data_time: string;
  duration_ms: number;
  stocks: { total: number; ok: number; failed: number; invalid: number; insufficient: number };
  sources: RefreshSourceSummary[];
  data_kinds?: DataKindResult[];
  adopted: Record<string, number>;
  warnings: string[];
  indices: Record<string, { source: string | null; kind: string; error: string | null }>;
  screening?: { mode: Mode; candidates: number; scanned: number; excluded: Record<string, number> };
  screening_error?: string;
  notifications?: number;
}

export type RefreshStatus = "running" | "done" | "partial" | "error";

export interface RefreshRun {
  id: number;
  trigger: "manual" | "auto";
  status: RefreshStatus;
  message: string;
  started_at: string;
  finished_at: string | null;
  summary: RefreshSummary | null;
}

export interface Capabilities {
  m1: "native" | "aggregated" | "none";
  m5: "native" | "aggregated" | "none";
  m15: "native" | "aggregated" | "none";
  daily: "native" | "none";
  quote: boolean;
  volume: boolean;
  vwap: boolean;
  intraday_today: boolean;
  history_intraday: boolean;
  latency: "realtime" | "delayed" | "eod" | "sample";
  delay_sec: number;
  min_refresh_interval_sec: number;
  indices: string[];
  notes: string;
  /** データの種類ごとの用途（取引中の判定に使えるか） */
  roles?: SourceRole[];
}

export interface DataStatusResponse {
  status: DataStatus;
  sources: { name: string; label: string; kind: string; capabilities: Capabilities }[];
  priority: string[];
  stocks: Partial<Record<StockState, number>>;
  refresh: {
    interval_sec: number;
    options: { value: number; label: string; allowed: boolean; reason: string | null }[];
  };
  last_run: RefreshRun | null;
  sample: boolean;
}

export interface DailySummary {
  date: string;
  close: number;
  prev_close: number;
  change: number;
  change_pct: number;
  volume: number;
  sma5: number | null;
  sma25: number | null;
  sma75: number | null;
  rsi14: number | null;
  atr14: number | null;
  avg_turnover_20d: number | null;
  trend: string;
  high_20d: number;
  low_20d: number;
}

export interface StockLink {
  name: string;
  label: string;
  url: string;
  note: string;
}

export interface RiskStatus {
  allow_new: boolean;
  reasons: string[];
  daily_pnl: number;
  daily_loss_limit: number;
  remaining_loss_budget: number;
  open_positions: number;
  consecutive_losses: number;
  capital_in_use: number;
  capital_available: number;
}

export interface CandidateSummary {
  rank: number | null;
  code: string;
  name: string;
  market: string;
  price: number;
  change: number;
  change_pct: number;
  volume: number;
  turnover: number;
  score: number;
  label: Label;
  direction: Direction;
  entry_low: number;
  entry_high: number;
  take_profit: number;
  stop_loss: number;
  shares: number;
  rr: number | null;
  reasons: string[];
  triggers: string[];
  failed_gates: string[];
  as_of: string;
  data_state?: StockState;
  reference_only?: boolean;
}

export interface IndexQuote {
  code: string;
  name: string;
  price: number | null;
  change: number | null;
  change_pct: number | null;
  spark: number[];
  as_of: string | null;
  error: string | null;
}

export interface Mover {
  code: string;
  name: string;
  price: number;
  change_pct: number;
}

export interface Overview {
  status: DataStatus;
  session: string;
  mode: Mode;
  indices: IndexQuote[];
  breadth: { advancers: number; decliners: number; unchanged: number; universe: number };
  gainers: Mover[];
  losers: Mover[];
  signals: CandidateSummary[];
  featured: CandidateSummary[];
  risk: RiskStatus;
}

export interface Screening {
  as_of: string | null;
  mode: Mode;
  candidates: CandidateSummary[];
  watch: CandidateSummary[];
  excluded: Record<string, number>;
  scanned: number;
  status: DataStatus;
  risk: RiskStatus;
  thresholds: { strong: number; candidate: number };
}

export interface Gate {
  key: string;
  label: string;
  passed: boolean;
}

export interface Component {
  key: string;
  name: string;
  score: number;
  max: number;
}

export interface Plan {
  direction: Direction;
  entry: number;
  entry_low: number;
  entry_high: number;
  stop_loss: number;
  take_profit: number;
  risk_per_share: number;
  reward_per_share: number;
  rr_gross: number;
  rr_net: number | null;
  shares: number;
  capital_needed: number;
  expected_profit: number;
  expected_loss: number;
  costs: number;
  tp_basis: string;
  sl_basis: string;
  ok: boolean;
  problems: string[];
  notes: string[];
}

export interface SideAnalysis {
  direction: Direction;
  score: number;
  components: Component[];
  reasons: string[];
  triggers: { key: string; name: string }[];
  gates: Gate[];
  label: Label;
  plan: Plan;
}

export interface Features {
  price: number;
  prev_close: number;
  change: number;
  change_pct: number;
  volume: number;
  turnover: number;
  vwap: number | null;
  m5_rsi: number | null;
  m5_atr: number | null;
  m5_vol_ratio: number | null;
  m5_macd_hist: number | null;
  m15_sma5: number | null;
  m15_sma25: number | null;
  m15_sma75: number | null;
  as_of: string;
}

export interface AnalysisBase {
  code: string;
  name: string;
  market: string;
  mode: Mode;
  status: DataStatus;
  data?: StockQuality;
}

export type Analysis =
  | (AnalysisBase & { available: false; reason: string; daily_summary?: DailySummary | null })
  | (AnalysisBase & {
      available: true;
      shortable: boolean;
      label: Label;
      direction: Direction;
      score: number;
      features: Features;
      best: SideAnalysis;
      other: SideAnalysis;
      blocked_by_risk: string[];
      blocked_by_data?: string[];
      data_state?: StockState;
      reference_only?: boolean;
      thresholds: { strong: number; candidate: number };
      settings: { capital: number; min_rr: number; max_loss_per_trade_pct: number };
    });

export interface Explanation {
  source: "llm" | "template";
  as_of: string;
  summary: string;
  points: string[];
  risks: string[];
  note: string;
}

export interface ChartPoint {
  time: number;
  value: number;
}

export interface BarsResponse {
  code: string;
  tf: Timeframe;
  status: DataStatus;
  bars: {
    time: number;
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;
    /** 欠けている1分足の数（集計した足のみ） */
    missing?: number;
    confirmed?: boolean;
  }[];
  /** 分足の対象日 */
  target_date?: string | null;
  data?: StockQuality;
  overlays: Partial<Record<"sma5" | "sma25" | "sma75" | "bb_upper" | "bb_lower" | "vwap", ChartPoint[]>>;
  oscillators?: { rsi: ChartPoint[]; macd: ChartPoint[]; signal: ChartPoint[]; hist: ChartPoint[] };
}

export interface NotifySettings {
  new_candidate: boolean;
  entry_ready: boolean;
  take_profit: boolean;
  stop_loss: boolean;
  volume_surge: boolean;
  price_spike: boolean;
  signal_invalidated: boolean;
}

export interface Settings {
  mode: Mode;
  capital: number;
  max_loss_per_trade_pct: number;
  daily_max_loss_pct: number;
  max_positions: number;
  max_consecutive_losses: number;
  min_rr: number;
  fee_per_order_yen: number;
  fee_rate_pct: number;
  slippage_ticks: number;
  min_avg_turnover_yen: number;
  max_spread_ticks: number;
  cautious_strong: number;
  cautious_candidate: number;
  aggressive_strong: number;
  aggressive_candidate: number;
  min_volume_ratio_cautious: number;
  volume_surge_ratio: number;
  spike_pct: number;
  max_candidates: number;
  notify: NotifySettings;
  refresh_interval_sec: 0 | 30 | 60 | 300;
  delayed_policy: "reference" | "exclude";
  source_priority: string[];
  crosscheck_tolerance_pct: number;
}

export interface WatchItem {
  code: string;
  name: string;
  note: string;
  price: number | null;
  change_pct: number | null;
  label: Label | null;
  direction: Direction | null;
  score: number | null;
  error: string | null;
  data_state?: StockState;
}

export interface StockHit {
  code: string;
  name: string;
  market: string;
  shortable: boolean;
}

export interface Trade {
  id: number;
  code: string;
  name: string;
  direction: Direction;
  mode: Mode;
  signal_id: number | null;
  entry_price: number;
  exit_price: number | null;
  shares: number;
  fee: number;
  opened_at: string;
  closed_at: string | null;
  planned_entry_low: number | null;
  planned_entry_high: number | null;
  planned_tp: number | null;
  planned_sl: number | null;
  exit_reason: "take_profit" | "stop_loss" | "manual" | null;
  pnl: number | null;
  note: string;
  current_price: number | null;
  unrealized: number | null;
}

export interface Portfolio {
  capital: number;
  equity: number;
  realized_total: number;
  today_realized: number;
  unrealized: number;
  trades_closed: number;
  wins: number;
  win_rate: number | null;
  risk: RiskStatus;
  as_of: string;
}

export interface Notice {
  id: number;
  type: string;
  type_name: string;
  code: string | null;
  title: string;
  body: string;
  created_at: string;
  read: boolean;
}

export interface Health {
  ok: boolean;
  provider: string;
  sources?: string[];
  sample?: boolean;
  llm: boolean;
  push: boolean;
  auth_required: boolean;
}

export interface BtMetrics {
  trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  total_pnl: number;
  gross_profit?: number;
  gross_loss?: number;
  avg_win: number;
  avg_loss: number;
  profit_factor: number | null;
  max_drawdown: number;
  expectancy: number;
  max_win_streak: number;
  max_loss_streak: number;
}

export interface BtTrade {
  day: string;
  code: string;
  name: string;
  direction: Direction;
  score: number;
  triggers: string[];
  entry_time: string;
  entry: number;
  exit_time: string;
  exit: number;
  shares: number;
  reason: "take_profit" | "stop_loss" | "close";
  pnl: number;
  hold_minutes: number;
}

export interface BacktestRun {
  id: number;
  created_at: string;
  status: "running" | "done" | "error";
  params: {
    mode: Mode;
    days: number;
    codes: string[] | null;
    provider: string;
    provider_label?: string;
    data_kind?: "sample" | "real";
    group?: string | null;
  };
  metrics: BtMetrics | null;
  error: string | null;
  result?: { mode: Mode; days: string[]; metrics: BtMetrics; trades: BtTrade[]; equity: { day: string; time: string; equity: number }[];
    skipped?: Record<string, number>;
    notes?: string[];
  } | null;
}

export interface GroupStat {
  n: number;
  win_rate: number;
  pnl: number;
  avg: number;
}

export interface ReviewStats {
  n: number;
  win_rate?: number;
  total_pnl?: number;
  by_mode?: Record<string, GroupStat>;
  by_direction?: Record<string, GroupStat>;
  by_trigger?: Record<string, GroupStat>;
  by_hour?: Record<string, GroupStat>;
  by_score?: Record<string, GroupStat>;
  entry_accuracy?: number | null;
  take_profit_rate?: number;
  stop_loss_rate?: number;
  avg_hold_win?: number | null;
  avg_hold_loss?: number | null;
  win_patterns?: string[];
  loss_patterns?: string[];
}

export interface Proposal {
  id: number;
  key: string;
  current_value: number;
  proposed_value: number;
  reason: string;
  status: "pending" | "approved" | "rejected";
}

export interface Review {
  id: number;
  created_at: string;
  period_from: string | null;
  period_to: string | null;
  stats: ReviewStats;
  narrative: string;
  narrative_source: "llm" | "template";
  proposals: Proposal[];
}

/** 個別銘柄の株価取得の結果 */
export interface StockFetchResult {
  code: string;
  name: string;
  market: string;
  quote: {
    price: number;
    prev_close: number;
    change: number;
    change_pct: number | null;
    as_of: string;
    /** 価格の対象日 */
    target_date?: string;
    basis: string;
  } | null;
  data: StockQuality;
  sources_tried: { source: string; label: string; status: string; error: string | null }[];
  note: string | null;
}

/** 株価の予想レンジ（統計的な目安。保証ではない） */
export interface ForecastPoint {
  time: string;
  center: number;
  lo68: number;
  hi68: number;
  lo95: number;
  hi95: number;
}

export interface ForecastResponse {
  code: string;
  name: string;
  tf: "5m";
  steps: number;
  data: StockQuality;
  disclaimer: string;
  method: string;
  available: boolean;
  reason?: string;
  sample?: boolean;
  reference_only?: boolean;
  history?: { time: string; close: number; high: number; low: number }[];
  base_time?: string;
  base_price?: number;
  sigma_pct?: number;
  drift_pct?: number;
  points?: ForecastPoint[];
  calibration?: {
    samples: number;
    within68_pct: number | null;
    within95_pct: number | null;
    direction_samples: number;
    direction_hit_pct: number | null;
  };
  returns_used?: number;
  notes?: string[];
  z68?: number;
  z95?: number;
}

// ---- 研究モジュール（AI総合予測・AITJ） ----
export type DomainState = "sample" | "partial" | "missing" | "available";
export interface DataDomain {
  key: string;
  label: string;
  status: DomainState;
  detail: string;
  needs: string;
}
export interface AitjComponent {
  label: string;
  score: number | null;
  weight: number;
}
export interface Aitj {
  value: number | null;
  coverage: number;
  components: Record<string, AitjComponent>;
  missing: string[];
}
export interface ReasonItem {
  feature: string;
  label: string;
  component: string;
  value: number | null;
  x: number | null;
}
export interface HorizonPrediction {
  available: boolean;
  label: string;
  reason?: string;
  horizon?: string;
  group?: string;
  base_price?: number;
  base_time?: string;
  target_time?: string;
  pred_logret?: number;
  pred_price?: number;
  pred_change_pct?: number;
  p_up?: number;
  p_down?: number;
  direction?: "up" | "down" | "flat";
  range?: { lo68: number; hi68: number; lo95: number; hi95: number } | null;
  max_up_est?: number | null;
  max_down_est?: number | null;
  confidence?: number;
  confidence_label?: string;
  model?: {
    candidate: string;
    label: string;
    n_train: number;
    validation: { auc: number | null; hit: number | null; n: number; base_up: number | null; period: [string, string] };
  };
  aitj?: Aitj;
  reasons?: { available: boolean; method?: string; plus?: ReasonItem[]; minus?: ReasonItem[]; note?: string };
  note?: string;
}
export interface Dfi {
  value: number | null;
  freshness: number;
  quality: number;
  consistency: number | null;
  source: number;
  usable: boolean;
  min: number;
  notes: string[];
}
export interface AiForecastResponse {
  code: string;
  name: string;
  sector: string | null;
  sector_source: string;
  sample: boolean;
  domains: DataDomain[];
  status: "ready" | "training" | "unavailable";
  reason?: string;
  dfi?: Dfi;
  disclaimer?: string;
  model_status?: {
    approved: boolean;
    run_id: number | null;
    label: string;
    trained_at: string;
    train_end: string;
    periods: Record<string, [string, string]>;
    data_kind: "sample" | "real";
  };
  horizons?: Record<string, HorizonPrediction>;
}

export interface ResearchSummaryRow {
  horizon: string;
  label: string;
  candidate: string;
  auc: number | null;
  hit: number | null;
  logloss: number | null;
  brier: number | null;
  ece: number | null;
  base_up: number | null;
  expectancy: number | null;
  pf: number | null;
  trades: number;
  proposed: boolean;
}
export interface GroupMetric {
  key: string;
  n: number;
  auc: number | null;
  hit: number | null;
  base_up: number | null;
}
export interface HorizonReport {
  horizon: string;
  label: string;
  group: string;
  error?: string;
  periods?: { dev: [string, string]; holdout: [string, string] };
  n?: { dev: number; holdout: number };
  univariate?: { feature: string; ic: number | null; stable: boolean; component: string }[];
  redundant_pairs?: { a: string; b: string; rho: number }[];
  candidates?: { name: string; label: string; auc: number | null; hit: number | null; logloss: number | null; fold_auc: (number | null)[] }[];
  selection?: { chosen: string; reason: string; holdout_confirmed: boolean; proposed: string; note: string };
  adoption_rule?: string;
  auc_ci?: Record<string, [number, number] | null>;
  by_regime?: { trend: GroupMetric[]; volatility: GroupMetric[] };
  by_sector?: GroupMetric[];
  by_stock?: { worst: GroupMetric[]; best: GroupMetric[] };
  regression?: { rmse: number | null; mae: number | null; rmse_zero: number | null; ic: number | null };
  range?: { coverage68: number | null; coverage95: number | null };
  importance?: { feature: string; value: number | null }[];
  shap_like?: { feature: string; value: number | null }[];
  existing_comparison?: {
    n: number;
    existing: { auc: number | null; hit: number | null };
    new: { auc: number | null; hit: number | null };
    note: string;
  };
  base_up_holdout?: number | null;
}
export interface ResearchRun {
  id: number;
  created_at: string;
  status: "running" | "done" | "error";
  approval: "pending" | "approved" | "rejected" | "replaced";
  decided_at: string | null;
  error: string | null;
  data_kind: "sample" | "real" | null;
  params: Record<string, unknown>;
  proposal: Record<string, { candidate: string; aitj_weights: Record<string, number> | null }> | null;
  summary: ResearchSummaryRow[] | null;
  report?: {
    disclaimers: string[];
    provider_label: string;
    horizons: Record<string, HorizonReport>;
    dataset_intraday?: { rows: number; from: string; to: string; codes: number };
    dataset_daily?: { rows: number; from: string; to: string; codes: number };
    elapsed_sec: number;
  };
}
