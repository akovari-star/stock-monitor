export type RangeCode = "1D" | "1W" | "1M" | "3M" | "6M" | "YTD" | "1Y" | "2Y" | "5Y" | "10Y" | "ALL";
export type Interval = "5m" | "15m" | "60m" | "1d" | "1wk" | "1mo";
export type ChartType = "area" | "line" | "candle" | "ohlc";
export type Mode = "price" | "ta";
export type View = "instrument" | "compare";

export interface Quote {
  symbol: string;
  name?: string | null;
  short_name?: string | null;
  exchange?: string | null;
  currency?: string | null;
  type?: string | null;
  price_hint?: number | null;
  price: number | null;
  prev_close: number | null;
  change: number | null;
  change_pct: number | null;
  market_state: "open" | "closed" | "unknown";
  market_time?: number | null;
  fetched_at?: number | null;
  delay_min?: number | null;
  stale: boolean;
  error?: string | null;
  spark?: number[];
}

export interface WatchlistItem {
  symbol: string;
  group: string;
}

export interface Watchlist {
  id: number;
  name: string;
  position: number;
  sort_mode: "custom" | "name" | "change" | "symbol";
  items: WatchlistItem[];
}

export interface Bar {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
  v: number | null;
}

export interface History {
  symbol: string;
  range: RangeCode;
  interval: Interval;
  currency?: string;
  bars: Bar[];
  visible_from: number;
  /** older bars can be loaded by scrolling left (from_t) */
  has_more?: boolean;
  base: number;
  last: number;
  change: number;
  change_pct: number | null;
  events: { dividends: { t: number; amount: number }[]; splits: { t: number; num: number; den: number }[] };
  stale: boolean;
  error?: string | null;
  fetched_at?: number | null;
}

export interface InstrumentInfo {
  symbol: string;
  name?: string;
  short_name?: string;
  exchange?: string;
  exchange_code?: string;
  currency?: string;
  type?: string;
  timezone?: string;
  price_hint?: number;
  quote: Quote;
  stats: Record<string, number>;
}

export interface SearchHit {
  symbol: string;
  name: string;
  exchange: string;
  type: string;
}

export interface NewsItem {
  id: string;
  title: string;
  publisher: string;
  link: string;
  published: number;
  summary: string;
}

export type IndicatorKind =
  | "sma" | "ema" | "rsi" | "macd" | "bb" | "atr" | "adx" | "stoch" | "vwap" | "obv" | "ichimoku" | "fib";

export interface IndicatorConfig {
  id: string;
  kind: IndicatorKind;
  params: Record<string, number>;
  color: string;
  width: number;
  visible: boolean;
}

export interface AnalysisItem {
  id: string;
  title: string;
  score: number | null;
  weight: number | null;
  summary: string;
  details: string[];
}

export interface Analysis {
  symbol: string;
  interval: string;
  bars: number;
  score: number | null;
  rating: string | null;
  rating_label: string;
  items: AnalysisItem[];
  levels?: { supports: { price: number; touches: number }[]; resistances: { price: number; touches: number }[] };
  weights: Record<string, number>;
  stale?: boolean;
}

export interface Alert {
  id: number;
  symbol: string;
  kind: string;
  params: Record<string, any>;
  enabled: boolean;
  notify_app: boolean;
  notify_browser: boolean;
  notify_email: boolean;
  note: string;
  armed: boolean;
  last_state?: string | null;
  last_checked_at?: number | null;
  last_triggered_at?: number | null;
  created_at: number;
}

export interface AlertEvent {
  id: number;
  alert_id: number | null;
  symbol: string;
  message: string;
  value: number | null;
  triggered_at: number;
  read: number;
  notify_browser?: number;
  notify_app?: number;
}

export interface AppConfig {
  version: string;
  source: string;
  limitations: string[];
  news_enabled: boolean;
  smtp_configured: boolean;
  quote_interval: number;
  /** true inside the native macOS app (notifications are posted natively by the backend) */
  desktop?: boolean;
}

export interface Point { t: number; p: number }

export type DrawingType = "hline" | "vline" | "trend" | "channel" | "zone" | "fib" | "rect" | "text" | "measure";

export interface Drawing {
  id: string;
  type: DrawingType;
  points: Point[];
  color: string;
  width: number;
  text?: string;
}

export interface CompareSeries {
  symbol: string;
  name: string;
  currency: string;
  orig_currency?: string;
  points: { t: number; v: number }[];
  first: number;
  last: number;
  change_pct: number;
}

export interface CompareResult {
  series: CompareSeries[];
  mode: string;
  currency: string | null;
  range: string;
  adjusted?: boolean;
  notes: string[];
  stale: boolean;
}
