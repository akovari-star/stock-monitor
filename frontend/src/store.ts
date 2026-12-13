import { create } from "zustand";
import { api, enc } from "./api";
import type {
  AppConfig, ChartType, IndicatorConfig, Interval, Mode, Quote, RangeCode, View, Watchlist,
} from "./types";
import type { Lang } from "./i18n";

export interface Prefs {
  lang: Lang;
  selected: string | null;
  activeWl: number | null;
  mode: Mode;
  range: RangeCode;
  taRange: RangeCode;
  taInterval: Interval | "auto";
  chartType: ChartType;
  taChartType: ChartType;
  logScale: boolean;
  showVolume: boolean;
  showEvents: boolean;
  indicators: IndicatorConfig[];
  newsEnabled: boolean;
  sidebarWidth: number;
  analysisTf: "1d" | "1wk" | "1mo";
  compare: { symbols: string[]; mode: "price" | "pct" | "norm100"; currency: string | null; adjusted: boolean; range: RangeCode };
  collapsedGroups: string[];
}

export const DEFAULT_INDICATORS: IndicatorConfig[] = [
  { id: "sma50", kind: "sma", params: { period: 50 }, color: "#0a84ff", width: 2, visible: true },
  { id: "sma200", kind: "sma", params: { period: 200 }, color: "#ff9f0a", width: 2, visible: true },
  { id: "rsi", kind: "rsi", params: { period: 14 }, color: "#bf5af2", width: 2, visible: true },
  { id: "macd", kind: "macd", params: { fast: 12, slow: 26, signal: 9 }, color: "#0a84ff", width: 2, visible: true },
];

const DEFAULT_PREFS: Prefs = {
  lang: "en",
  selected: null,
  activeWl: null,
  mode: "price",
  range: "1D",
  taRange: "1Y",
  taInterval: "auto",
  chartType: "area",
  taChartType: "candle",
  logScale: false,
  showVolume: false,
  showEvents: true,
  indicators: DEFAULT_INDICATORS,
  newsEnabled: true,
  sidebarWidth: 320,
  analysisTf: "1d",
  compare: { symbols: ["^GSPC", "^STOXX"], mode: "norm100", currency: null, adjusted: false, range: "1Y" },
  collapsedGroups: [],
};

export interface Toast {
  id: number;
  text: string;
  kind: "info" | "error" | "alert";
}

interface State extends Prefs {
  auth: "unknown" | "login" | "ok";
  config: AppConfig | null;
  watchlists: Watchlist[];
  quotes: Record<string, Quote>;
  view: View;
  panel: null | "alerts" | "settings";
  toasts: Toast[];
  unreadAlerts: number;
  fullscreen: boolean;
  mobileDetail: boolean;
  searchFocusTick: number;
  chartResetTick: number;

  setPrefs: (p: Partial<Prefs>) => void;
  set: (p: Partial<State>) => void;
  toast: (text: string, kind?: Toast["kind"]) => void;
  dismissToast: (id: number) => void;
  loadWatchlists: () => Promise<void>;
  refreshQuotes: (symbols?: string[]) => Promise<void>;
  select: (symbol: string) => void;
}

const LS_KEY = "stockmonitor.prefs";

function loadLocalPrefs(): Prefs {
  try {
    const raw = localStorage.getItem(LS_KEY);
    if (raw) return { ...DEFAULT_PREFS, ...JSON.parse(raw) };
  } catch {
    /* ignore */
  }
  return { ...DEFAULT_PREFS };
}

let saveTimer: ReturnType<typeof setTimeout> | null = null;
function persist(p: Prefs) {
  try {
    localStorage.setItem(LS_KEY, JSON.stringify(p));
  } catch {
    /* ignore */
  }
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    api.put("/api/settings", { prefs: p }).catch(() => undefined);
  }, 800);
}

export function prefsOf(s: State): Prefs {
  const out: any = {};
  for (const k of Object.keys(DEFAULT_PREFS)) out[k] = (s as any)[k];
  return out as Prefs;
}

let toastId = 1;

export const useStore = create<State>((set, get) => ({
  ...loadLocalPrefs(),
  auth: "unknown",
  config: null,
  watchlists: [],
  quotes: {},
  view: "instrument",
  panel: null,
  toasts: [],
  unreadAlerts: 0,
  fullscreen: false,
  mobileDetail: false,
  searchFocusTick: 0,
  chartResetTick: 0,

  setPrefs: (p) => {
    set(p as any);
    persist(prefsOf(get()));
  },
  set: (p) => set(p as any),
  toast: (text, kind = "info") => {
    const id = toastId++;
    set({ toasts: [...get().toasts, { id, text, kind }].slice(-4) });
    setTimeout(() => get().dismissToast(id), kind === "alert" ? 12000 : 5000);
  },
  dismissToast: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),

  loadWatchlists: async () => {
    const wls = await api.get<Watchlist[]>("/api/watchlists");
    const st = get();
    let active = st.activeWl;
    if (!wls.find((w) => w.id === active)) active = wls[0]?.id ?? null;
    set({ watchlists: wls, activeWl: active });
    const wl = wls.find((w) => w.id === active);
    if (wl && (!st.selected || st.selected === "") && wl.items.length) {
      get().setPrefs({ selected: wl.items[0].symbol });
    }
  },

  refreshQuotes: async (symbols) => {
    const st = get();
    const wl = st.watchlists.find((w) => w.id === st.activeWl);
    let syms = symbols ?? wl?.items.map((i) => i.symbol) ?? [];
    if (st.selected && !syms.includes(st.selected)) syms = [...syms, st.selected];
    if (!syms.length) return;
    const chunks: string[][] = [];
    for (let i = 0; i < syms.length; i += 150) chunks.push(syms.slice(i, i + 150));
    for (const ch of chunks) {
      const qs = await api.get<Quote[]>(`/api/quotes?symbols=${enc(ch.join(","))}`);
      const next = { ...get().quotes };
      let changed = false;
      for (const q of qs) {
        const old = next[q.symbol];
        if (!old || old.price !== q.price || old.fetched_at !== q.fetched_at || old.name !== q.name || old.stale !== q.stale ||
            old.market_state !== q.market_state || (old.spark?.length ?? 0) !== (q.spark?.length ?? 0)) {
          next[q.symbol] = q;
          changed = true;
        }
      }
      if (changed) set({ quotes: next });
    }
  },

  select: (symbol) => {
    get().setPrefs({ selected: symbol });
    set({ view: "instrument", mobileDetail: true });
  },
}));

/** Merge server-side prefs (they win over localStorage on first load). */
export async function loadServerPrefs() {
  try {
    const s = await api.get<{ prefs?: Partial<Prefs> }>("/api/settings");
    if (s && s.prefs) {
      const merged = { ...DEFAULT_PREFS, ...s.prefs };
      useStore.setState(merged as any);
      try {
        localStorage.setItem(LS_KEY, JSON.stringify(merged));
      } catch {
        /* ignore */
      }
    }
  } catch {
    /* ignore */
  }
}

export function activeWatchlist(s: State): Watchlist | undefined {
  return s.watchlists.find((w) => w.id === s.activeWl);
}
