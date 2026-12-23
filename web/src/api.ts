// Llamadas a la API del agente y forma de los datos que devuelve (ver src/broker/api/).

export interface Session {
  logged_in: boolean;
  demo: boolean;
}

/** Fondo del S&P 500 donde está el dinero que no se usa. */
export interface Fund {
  quantity: number;
  price: number;
  price_at: string | null;
  value: number;
  unrealized: number;
  realized: number;
  orders: { id: number; at: string; side: string; quantity: number; price: number }[];
}

export interface Overview {
  now: string;
  agent: {
    alive: boolean;
    stopped: boolean;
    heartbeat: string | null;
    last_closing: string | null;
    last_error: { at: string; text: string } | null;
    market_open: boolean;
  };
  equity: number;
  initial_capital: number;
  return_pct: number;
  benchmark_return_pct: number | null;
  cash: number;
  invested: number;
  fund: Fund;
  positions: number;
  unrealized: number;
  realized: number;
  realized_eur: number;
  trades: number;
  wins: number;
}

/** Una de las dos partes del capital: «short» (corto plazo) o «long» (largo plazo). */
export interface Sleeve {
  name: string;
  total: number;
  cash: number;
  invested: number;
  share_pct: number;
}

export interface Allocation {
  long_share_pct: number;
  sleeves: Sleeve[];
  transition: { source: string; remaining: number; deadline: string } | null;
}

export interface AllocationPreview {
  source: string | null;
  amount: number;
  free_now: number;
  to_release: number;
}

export interface Position {
  id: number;
  ticker: string;
  strategy: string;
  opened_at: string;
  sessions: number;
  quantity: number;
  entry_price: number;
  price: number;
  price_at: string;
  price_is_close: boolean;
  stop: number;
  target: number;
  value: number;
  pnl: number;
  pnl_pct: number;
  pnl_eur: number | null;
  score: number;
  details: string[];
  weight_pct: number;
}

export interface EquityPoint {
  day: string;
  account: number;
  benchmark: number;
}

export interface Trade {
  id: number;
  ticker: string;
  strategy: string;
  kind: string;
  entry_at: string;
  entry_price: number;
  exit_at: string;
  exit_price: number;
  quantity: number;
  reason: string;
  commissions: number;
  entry_fx: number | null;
  exit_fx: number | null;
  pnl: number;
  return_pct: number;
  pnl_eur: number | null;
  note: string;
  days: number;
}

export interface Summary {
  key: string;
  trades: number;
  wins: number;
  pnl: number;
  pnl_eur: number;
}

export interface Trades {
  trades: Trade[];
  by_month: Summary[];
  by_year: Summary[];
  by_strategy: Summary[];
  by_ticker: Summary[];
}

export interface Decision {
  id: number;
  signal_date: string;
  ticker: string;
  strategy: string;
  status: string;
  reason: string;
  score: number;
  price: number;
  stop: number;
  target: number;
  components: Record<string, number>;
  details: string[];
  evaluations: { horizon_days: number; return_pct: number; benchmark_return_pct: number }[];
}

export interface PriceBar {
  day: string;
  open: number;
  high: number;
  low: number;
  close: number;
}

/** Orden de compra puesta a mano. */
export interface OrderValues {
  quantity: number;
  limit_price: number;
  stop: number;
  target: number;
}

export interface BuyOrder extends OrderValues {
  id: number;
  created_at: string;
  ticker: string;
  status: string;
  reason: string;
  closed_at: string | null;
}

export interface Stock {
  ticker: string;
  tickers: string[];
  prices: PriceBar[];
  position: Position | null;
  /** Orden de compra activa. */
  order: BuyOrder | null;
  /** Valores iniciales del formulario de compra; null si ahora no se puede pedir una. */
  suggested_order: OrderValues | null;
  /** «auto», una estrategia o «none». */
  strategy_choice: string;
  /** Stop más bajo que permite el perfil de riesgo. */
  lowest_stop: number | null;
  trades: Trade[];
  decisions: Decision[];
}

export interface StrategyInfo {
  name: string;
  sleeve: string;
  enabled: boolean;
  summary: string;
  idea: string;
  buys: string[];
  sells: string[];
  review: string;
  weakness: string;
  backtest: { annual_pct: number; worst_drop_pct: number };
}

export interface Strategies {
  strategies: StrategyInfo[];
  /** Resultado del S&P 500 en el mismo periodo. */
  index: { annual_pct: number; worst_drop_pct: number };
  long_capital: boolean;
  stocks: { id: string; choice: string; position: string | null }[];
}

export interface RiskProfile {
  name: string;
  risk_per_trade: number;
  max_position_pct: number;
  max_exposure_pct: number;
  max_open_positions: number;
  max_buys_per_day: number;
  max_stop_distance_pct: number;
  max_daily_loss_pct: number;
  max_weekly_loss_pct: number;
  min_score: number;
}

export interface Settings {
  risk_profile: string;
  trading_enabled: boolean;
  breakout_enabled: boolean;
  breakout: Record<string, number>;
  momentum_enabled: boolean;
  long_term_enabled: boolean;
  long_share_pct: number;
  transition_days: number;
  fund_enabled: boolean;
  strategy_share_pct: number;
  min_cash_pct: number;
}

export interface SettingsResponse {
  settings: Settings;
  defaults: Record<string, number>;
  limits: Record<string, [number, number]>;
  profiles: RiskProfile[];
  changes: {
    id: number;
    changed_at: string;
    name: string;
    old_value: string;
    new_value: string;
  }[];
}

/** Error de la API con su código HTTP (401 = la sesión ha caducado). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, {
      method,
      // La API exige esta cabecera para aceptar cambios (protección CSRF).
      headers: { "Content-Type": "application/json", "X-Broker-Panel": "1" },
      body: body === undefined ? null : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "No hay conexión con el servidor del panel.");
  }
  if (!response.ok) {
    const data: unknown = await response.json().catch(() => null);
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new ApiError(
      response.status,
      typeof detail === "string" ? detail : `El servidor ha respondido con un error ${response.status}.`,
    );
  }
  return (await response.json()) as T;
}
