import { Component, useEffect, useRef, type ReactNode } from "react";
import { api, onUnauthorized } from "./api";
import { AlertsDrawer } from "./components/AlertsDrawer";
import { CompareView } from "./components/CompareView";
import { InstrumentView, RANGES } from "./components/InstrumentView";
import { Login } from "./components/Login";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { Sidebar, sortedRows } from "./components/Sidebar";
import { fmtPct, fmtPrice } from "./format";
import { activeWatchlist, loadServerPrefs, useStore } from "./store";
import type { AlertEvent, AppConfig } from "./types";

async function boot() {
  const [config] = await Promise.all([api.get<AppConfig>("/api/config"), loadServerPrefs()]);
  useStore.setState({ config });
  await useStore.getState().loadWatchlists();
  useStore.setState({ auth: "ok" });
  useStore.getState().refreshQuotes().catch(() => undefined);
}

export default function App() {
  const auth = useStore((s) => s.auth);

  useEffect(() => {
    const off = onUnauthorized(() => useStore.setState({ auth: "login" }));
    api
      .get<{ authenticated: boolean }>("/api/auth/me")
      .then((r) => (r.authenticated ? boot() : useStore.setState({ auth: "login" })))
      .catch(() => useStore.setState({ auth: "login" }));
    return () => {
      off();
    };
  }, []);

  if (auth === "unknown") return <div className="login" />;
  if (auth === "login") return <Login onDone={() => boot().catch(() => undefined)} />;
  return <Shell />;
}

function Shell() {
  const view = useStore((s) => s.view);
  const panel = useStore((s) => s.panel);
  const mobileDetail = useStore((s) => s.mobileDetail);
  const toasts = useStore((s) => s.toasts);
  const dismiss = useStore((s) => s.dismissToast);
  const interval = useStore((s) => s.config?.quote_interval ?? 60);
  const activeWl = useStore((s) => s.activeWl);
  const selected = useStore((s) => s.selected);
  const quote = useStore((s) => (s.selected ? s.quotes[s.selected] : undefined));
  const lang = useStore((s) => s.lang);
  const lastEvent = useRef<number>(-1);

  // quotes polling (pauses while the tab is hidden)
  useEffect(() => {
    const st = useStore.getState();
    st.refreshQuotes().catch(() => undefined);
    const tick = () => {
      if (document.visibilityState === "visible") useStore.getState().refreshQuotes().catch(() => undefined);
    };
    const h = setInterval(tick, interval * 1000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(h);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [interval, activeWl]);

  // alert notifications (evaluated server side; we only display)
  useEffect(() => {
    const poll = async () => {
      try {
        const since = Math.max(0, lastEvent.current);
        const r = await api.get<{ events: AlertEvent[]; unread: number }>(`/api/alerts/events?since=${since}&limit=20`);
        useStore.setState({ unreadAlerts: r.unread });
        const fresh = r.events.filter((e) => e.id > since);
        if (fresh.length) {
          const first = lastEvent.current < 0;
          lastEvent.current = Math.max(...fresh.map((e) => e.id));
          if (first) return; // do not replay history on page load
          for (const e of fresh.reverse()) {
            if (e.notify_app !== 0) useStore.getState().toast(`🔔 ${e.message}`, "alert");
            if (e.notify_browser !== 0 && !useStore.getState().config?.desktop && typeof Notification !== "undefined" && Notification.permission === "granted") {
              try {
                new Notification("Stock Monitor", { body: e.message, tag: `alert-${e.id}` });
              } catch {
                /* ignore */
              }
            }
          }
        } else if (lastEvent.current < 0) lastEvent.current = 0;
      } catch {
        /* ignore */
      }
    };
    poll();
    const h = setInterval(poll, 30000);
    return () => clearInterval(h);
  }, []);

  // window title
  useEffect(() => {
    document.title = selected && quote?.price != null
      ? `${selected} ${fmtPrice(quote.price, lang, quote.price_hint)} (${fmtPct(quote.change_pct, lang)}) – Stock Monitor`
      : "Stock Monitor";
  }, [selected, quote?.price, quote?.change_pct, lang]);

  // keyboard navigation
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = document.activeElement as HTMLElement | null;
      const typing = el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
      const st = useStore.getState();
      if ((e.key === "f" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        useStore.setState({ searchFocusTick: st.searchFocusTick + 1 });
        return;
      }
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape" && st.panel) {
        useStore.setState({ panel: null });
        return;
      }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        const rows = sortedRows(activeWatchlist(st), st.quotes, st.collapsedGroups).filter((r) => r.kind === "item") as { symbol: string }[];
        if (!rows.length) return;
        e.preventDefault();
        const i = rows.findIndex((r) => r.symbol === st.selected);
        const ni = e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i - 1);
        st.setPrefs({ selected: rows[ni < 0 ? 0 : ni].symbol });
        useStore.setState({ view: "instrument" });
        return;
      }
      if (e.key === "t" || e.key === "T") {
        st.setPrefs({ mode: st.mode === "ta" ? "price" : "ta" });
        return;
      }
      if (e.key === "f" || e.key === "F") {
        useStore.setState({ fullscreen: !st.fullscreen });
        return;
      }
      if (e.key === "r" || e.key === "R") {
        useStore.setState({ chartResetTick: st.chartResetTick + 1 });
        return;
      }
      const map: Record<string, number> = { "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6, "8": 7, "9": 8, "0": 9, "-": 10 };
      if (e.key in map) {
        const r = RANGES[map[e.key]];
        st.setPrefs(st.mode === "ta" ? { taRange: r } : { range: r });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className={"app" + (mobileDetail ? " detail" : "")}>
      <Sidebar />
      <main className="main">
        <ErrorBoundary key={view}>{view === "compare" ? <CompareView /> : <InstrumentView />}</ErrorBoundary>
      </main>
      {panel === "alerts" && <AlertsDrawer />}
      {panel === "settings" && <SettingsDrawer />}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={"toast " + t.kind} onClick={() => dismiss(t.id)}>
            {t.text}
          </div>
        ))}
      </div>
    </div>
  );
}

class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error) {
    console.error(error);
  }
  render() {
    if (this.state.error)
      return (
        <div className="main-inner">
          <p className="warn">⚠ {this.state.error.message}</p>
          <button className="btn" onClick={() => this.setState({ error: null })}>↻</button>
        </div>
      );
    return this.props.children;
  }
}
