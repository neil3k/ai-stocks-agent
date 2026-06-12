// ============================================================
// TypeScript type definitions matching API response schemas
// ============================================================

// --- Portfolio ---

export interface Position {
  ticker: string;
  trading212_ticker: string;
  quantity: number;
  average_cost: number;
  current_price: number;
  current_value: number;
  unrealised_pnl: number;
  unrealised_pnl_pct: number;
}

export interface Portfolio {
  total_value: number;
  available_cash: number;
  overall_return_pct: number;
  positions: Position[];
}

// --- Recommendations ---

export type RecommendationAction = 'BUY' | 'SELL' | 'HOLD' | 'WAIT';

export type RecommendationStatus = 'pending' | 'approved' | 'rejected' | 'expired';

export type OrderStatus = 'not_submitted' | 'submitted' | 'ambiguous' | 'failed';

export interface Recommendation {
  recommendation_id: string;
  ticker: string;
  action: RecommendationAction;
  conviction_score: number;
  suggested_allocation_gbp: number;
  quantity: number;
  holding_period_months: number;
  thesis: string;
  risks: string[];
  status: RecommendationStatus;
  created_at: string;
  expires_at: string;
  decision_at?: string;
  entry_price?: number;
  order_status?: OrderStatus;
}

export interface RecommendationsResponse {
  recommendations: Recommendation[];
  next_token?: string;
}

// --- Performance ---

export interface Performance {
  total_return_gbp: number;
  total_return_pct: number;
  win_rate_pct: number;
  average_holding_days: number;
  closed_trades: number;
  open_trades: number;
  stale_trades: number;
}

// --- Market Trends ---

export interface PricePoint {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface MovingAveragePoint {
  date: string;
  value: number;
}

export interface RsiPoint {
  date: string;
  value: number;
}

export interface SectorPerformance {
  sector: string;
  ytd_return_pct: number;
}

export interface MarketTrends {
  ticker: string;
  price_history: PricePoint[];
  moving_averages: {
    ma50: MovingAveragePoint[];
    ma200: MovingAveragePoint[];
  };
  rsi_14: RsiPoint[];
  sector_performance: SectorPerformance;
}

// --- Agent Activity ---

export interface AgentActivityError {
  ticker?: string;
  message: string;
  timestamp?: string;
}

export interface AgentActivity {
  run_id: string;
  started_at: string;
  completed_at: string;
  tickers_analysed: string[];
  recommendations_generated: number;
  errors: AgentActivityError[];
  trigger_type: 'scheduled' | 'manual';
  status: 'running' | 'completed' | 'failed';
  duration_ms: number;
}

export interface AgentActivityResponse {
  activities: AgentActivity[];
  next_token?: string;
}

// --- Scanner Discovery History ---

export type HistoryAction = 'added' | 'removed';

export interface DiscoveryRecord {
  record_id: string;
  user_id: string;
  ticker: string;
  action: HistoryAction;
  timestamp: string;
  conviction_score?: number;
  criteria_met: string[];
  consecutive_count?: number;
  reason?: string;
  ai_rationale?: string | null;
}

export interface ScannerHistoryResponse {
  records: DiscoveryRecord[];
  next_token?: string;
}

// --- Error ---

export interface ApiError {
  error: string;
  message: string;
}

// --- Approval / Rejection Responses ---

export interface ApproveResponse {
  recommendation_id: string;
  status: 'approved';
  decision_at: string;
  order_status: OrderStatus;
  entry_price: number;
  fill_price?: number;
}

export interface RejectResponse {
  recommendation_id: string;
  status: 'rejected';
  decision_at: string;
}
