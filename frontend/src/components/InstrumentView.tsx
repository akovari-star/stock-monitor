import { useCallback, useEffect, useRef, useState } from "react";
import { api, enc } from "../api";
import { PriceChart, type IndicatorData } from "../chart/PriceChart";
import {
  currencyLabel, fmtChange, fmtCompact, fmtDateTime, fmtNum, fmtPct, fmtPrice, fmtPriceCur, fmtTime, todayTitle,
} from "../format";
import { useT, type TKey } from "../i18n";
import { useStore } from "../store";
import type { ChartType, Drawing, DrawingType, History, InstrumentInfo, Interval, RangeCode } from "../types";
import { AnalysisPanel } from "./AnalysisPanel";
import { IndicatorBar } from "./IndicatorBar";
import { IChevronLeft, IFullscreen, IMore, IReset, ITrash, ToolIcons } from "./icons";
import { Menu, type MenuItem } from "./Menu";
import { News } from "./News";

export const RANGES: RangeCode[] = ["1D", "1W", "1M", "3M", "6M", "YTD", "1Y", "2Y", "5Y", "10Y", "ALL"];
const INTERVALS: Interval[] = ["5m", "15m", "60m", "1d", "1wk", "1mo"];
const TOOLS: (DrawingType | "cursor")[] = ["cursor", "hline", "vline", "trend", "channel", "zone", "fib", "rect", "text", "measure"];

const STAT_KEYS: { key: string; kind: "price" | "vol" | "pct" | "num" | "cap" }[] = [
  { key: "open", kind: "price" },
  { key: "prev_close", kind: "price" },
  { key: "day_high", kind: "price" },
  { key: "day_low", kind: "price" },
  { key: "volume", kind: "vol" },
  { key: "avg_volume", kind: "vol" },
  { key: "market_cap", kind: "cap" },
  { key: "high_52w", kind: "price" },
  { key: "low_52w", kind: "price" },
  { key: "pe", kind: "num" },
  { key: "forward_pe", kind: "num" },
  { key: "eps", kind: "num" },
  { key: "dividend_yield_pct", kind: "pct" },
  { key: "beta", kind: "num" },
  { key: "from_high_52w_pct", kind: "pct" },
  { key: "sma50", kind: "price" },
  { key: "sma200", kind: "price" },
];

export function InstrumentView() {
  const t = useT();
  const symbol = useStore((s) => s.selected);
  const lang = useStore((s) => s.lang);
  const mode = useStore((s) => s.mode);
  const ta = mode === "ta";
  const range = useStore((s) => (s.mode === "ta" ? s.taRange : s.range));
  const taInterval = useStore((s) => s.taInterval);
  const chartType = useStore((s) => (s.mode === "ta" ? s.taChartType : s.chartType));
  const logScale = useStore((s) => s.logScale);
  const showVolume = useStore((s) => s.showVolume);
  const showEvents = useStore((s) => s.showEvents);
  const indicators = useStore((s) => s.indicators);
  const newsEnabled = useStore((s) => s.newsEnabled && (s.config?.news_enabled ?? true));
  const fullscreen = useStore((s) => s.fullscreen);
  const resetTick = useStore((s) => s.chartResetTick);
  const quote = useStore((s) => (symbol ? s.quotes[symbol] : undefined));
  const quoteInterval = useStore((s) => s.config?.quote_interval ?? 60);
  const setPrefs = useStore((s) => s.setPrefs);

  const [info, setInfo] = useState<InstrumentInfo | null>(null);
  const [hist, setHist] = useState<History | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [indData, setIndData] = useState<IndicatorData>({});
  const [drawings, setDrawings] = useState<Drawing[]>([]);
  const [tool, setTool] = useState<DrawingType | "cursor">("cursor");
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [tick, setTick] = useState(0);
  const histKey = useRef("");
  // scroll-back: earliest display time requested for the current symbol/range/interval
  const [older, setOlder] = useState<{ key: string; from: number } | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);

  // periodic refresh
  useEffect(() => {
    const h = setInterval(() => setTick((x) => x + 1), Math.max(30, quoteInterval) * 1000);
    return () => clearInterval(h);
  }, [quoteInterval]);

  // instrument info + stats
  useEffect(() => {
    if (!symbol) return;
    const ctrl = new AbortController();
    api
      .get<InstrumentInfo>(`/api/instrument/${enc(symbol)}`, ctrl.signal)
      .then((r) => {
        setInfo(r);
        const st = useStore.getState();
        if (r.quote && st.quotes[symbol]) useStore.setState({ quotes: { ...st.quotes, [symbol]: { ...st.quotes[symbol], ...r.quote, spark: st.quotes[symbol].spark } } });
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => ctrl.abort();
  }, [symbol, tick]);

  useEffect(() => {
    setInfo((i) => (i && i.symbol === symbol ? i : null));
    setTool("cursor");
  }, [symbol]);

  // history
  const interval = ta && taInterval !== "auto" ? taInterval : undefined;
  const curKey = `${symbol}|${range}|${interval ?? ""}`;
  const fromT = older && older.key === curKey ? older.from : null;
  useEffect(() => {
    if (!symbol) return;
    const key = curKey;
    const isNew = key !== histKey.current;
    histKey.current = key;
    if (isNew) {
      setLoading(true);
      setError(null);
      setLoadingOlder(false);
      setHist((h) => (h && h.symbol === symbol ? h : null));
    }
    const ctrl = new AbortController();
    api
      .get<History>(
        `/api/history/${enc(symbol)}?range=${range}${interval ? `&interval=${interval}` : ""}${fromT != null ? `&from_t=${fromT}` : ""}`,
        ctrl.signal,
      )
      .then((h) => {
        setHist(h);
        setLoading(false);
        setLoadingOlder(false);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setLoading(false);
        setLoadingOlder(false);
        if (isNew) setHist(null);
        setError(e.message);
      });
    return () => ctrl.abort();
    // intraday ranges follow the quote refresh tick
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [symbol, range, interval, fromT, ["1D", "1W", "1M"].includes(range) ? tick : 0]);

  // load older bars when the chart is scrolled to its left edge: double the loaded span
  const needOlder = useCallback(() => {
    const h = hist;
    if (!h || !h.has_more || !h.bars.length || loadingOlder) return;
    const minSpan: Record<string, number> = { "5m": 2, "15m": 5, "60m": 20, "1d": 120, "1wk": 730, "1mo": 3650 };
    const span = Math.max(h.bars[h.bars.length - 1].t - h.visible_from, (minSpan[h.interval] ?? 30) * 86400);
    setLoadingOlder(true);
    setOlder({ key: curKey, from: h.visible_from - span });
  }, [hist, loadingOlder, curKey]);

  // indicators
  const visibleInd = indicators.filter((i) => i.visible);
  const indKey = JSON.stringify(visibleInd.map((i) => [i.id, i.kind, i.params]));
  useEffect(() => {
    if (!ta || !symbol || !hist || !visibleInd.length) {
      setIndData({});
      return;
    }
    const ctrl = new AbortController();
    const h = setTimeout(() => {
      api
        .post<{ items: IndicatorData }>(
          `/api/indicators/${enc(symbol)}`,
          { range, interval: interval ?? null, from_t: fromT, items: visibleInd.map((i) => ({ id: i.id, kind: i.kind, params: i.params })) },
          ctrl.signal,
        )
        .then((r) => setIndData(r.items))
        .catch(() => undefined);
    }, 150);
    return () => {
      clearTimeout(h);
      ctrl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ta, symbol, hist, indKey]);

  // drawings
  useEffect(() => {
    if (!symbol || !ta) return;
    api.get<Drawing[]>(`/api/drawings/${enc(symbol)}`).then(setDrawings).catch(() => setDrawings([]));
  }, [symbol, ta]);

  const saveDrawing = useCallback(
    (d: Drawing) => {
      if (!symbol) return;
      setDrawings((ds) => (ds.some((x) => x.id === d.id) ? ds.map((x) => (x.id === d.id ? d : x)) : [...ds, d]));
      const { id, ...data } = d;
      api.put(`/api/drawings/${enc(symbol)}/${id}`, { data }).catch((e) => useStore.getState().toast(e.message, "error"));
    },
    [symbol],
  );
  const deleteDrawing = useCallback(
    (id: string) => {
      if (!symbol) return;
      setDrawings((ds) => ds.filter((x) => x.id !== id));
      api.del(`/api/drawings/${enc(symbol)}/${id}`).catch(() => undefined);
    },
    [symbol],
  );

  // Esc leaves full screen
  useEffect(() => {
    if (!fullscreen) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && useStore.setState({ fullscreen: false });
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [fullscreen]);

  if (!symbol) {
    return (
      <div className="main-inner">
        <h1 className="page-title">
          {t("appName")} <span className="date">{todayTitle(lang)}</span>
        </h1>
      </div>
    );
  }

  const q = quote;
  const cur = info?.currency ?? q?.currency;
  const type = info?.type ?? q?.type;
  const hint = info?.price_hint ?? q?.price_hint;
  const price = q?.price ?? hist?.last ?? null;
  // 1D: the live quote's change vs. previous close (same figure as the watchlist row);
  // other ranges: change over the visible range from the history endpoint.
  const live1D = range === "1D" && q?.change_pct != null;
  const chg = live1D ? q!.change : hist && hist.range === range ? hist.change : null;
  const chgPct = live1D ? q!.change_pct : hist && hist.range === range ? hist.change_pct : null;
  const dir = (chgPct ?? 0) >= 0 ? "up" : "down";
  const state = q?.market_state ?? "unknown";
  const stale = q?.stale || hist?.stale;
  const displayName = info?.name ?? q?.name ?? q?.short_name ?? "";

  const menuItems: MenuItem[] = [
    { header: true, label: lang === "hu" ? "Grafikon típusa" : "Chart type" },
    ...(["area", "line", "candle", "ohlc"] as ChartType[]).map((c) => ({
      label: t(`chart_${c}` as TKey),
      checked: chartType === c,
      onClick: () => setPrefs(ta ? { taChartType: c } : { chartType: c }),
    })),
    { separator: true },
    { label: t("logScale"), checked: logScale, onClick: () => setPrefs({ logScale: !logScale }) },
    { label: t("volume"), checked: showVolume, onClick: () => setPrefs({ showVolume: !showVolume }) },
    { label: t("events"), checked: showEvents, onClick: () => setPrefs({ showEvents: !showEvents }) },
  ];

  const stats = info?.stats ?? {};
  const fmtStat = (k: string, kind: string) => {
    const v = stats[k];
    if (kind === "price") return fmtPrice(v, lang, hint);
    if (kind === "vol") return fmtCompact(v, lang);
    if (kind === "cap") return fmtCompact(v, lang);
    if (kind === "pct") return k === "dividend_yield_pct" ? `${fmtNum(v, lang, 2)}%` : fmtPct(v, lang);
    return fmtNum(v, lang, 2);
  };

  return (
    <div className="main-inner" data-testid="instrument-view">
      <button className="back-btn" onClick={() => useStore.setState({ mobileDetail: false })}>
        <IChevronLeft /> {t("watchlist")}
      </button>
      <div className="inst-head">
        <div style={{ minWidth: 0 }}>
          <div className="inst-title">
            <h1 data-testid="inst-symbol">{symbol === "^GSPC" ? "S&P 500" : symbol}</h1>
            <span className="nm">{displayName}</span>
          </div>
          <div className="inst-meta">
            {info?.exchange && <span>{info.exchange === "CCY" ? "FX" : info.exchange === "CCC" ? "Crypto" : info.exchange}</span>}
            {cur && <span>· {currencyLabel(cur, lang)}</span>}
            <span>
              ·{" "}
              <span className="dot" style={{ background: state === "open" ? "var(--green)" : state === "closed" ? "var(--text-3)" : "var(--orange)" }} />
              {state === "open" ? t("marketOpen") : state === "closed" ? t("marketClosed") : t("marketUnknown")}
            </span>
            {q?.delay_min ? <span className="warn">{t("delayed")} · {t("delayedBy", { n: q.delay_min })}</span> : null}
            {stale ? <span className="warn" data-testid="stale-warning">⚠ {t("staleData")}</span> : null}
          </div>
          <div className="price-line">
            <span className="px" data-testid="inst-price">{fmtPriceCur(price, cur, lang, type, hint)}</span>
            <span className={"chg " + dir}>
              {fmtChange(chg, lang, hint, price)} ({fmtPct(chgPct, lang)})
            </span>
            <span className="when">
              {state === "closed" ? t("atClose") : t("updated")}{" "}
              {q?.market_time ? (state === "closed" ? fmtDateTime(q.market_time, lang) : fmtTime(q.fetched_at ?? q.market_time, lang)) : ""}
            </span>
          </div>
        </div>
      </div>

      <div className="toolbar">
        <div className="ranges" role="tablist">
          {RANGES.map((r) => (
            <button
              key={r}
              role="tab"
              aria-selected={range === r}
              className={range === r ? "active" : ""}
              onClick={() => setPrefs(ta ? { taRange: r } : { range: r })}
            >
              {t(`range_${r}` as TKey)}
            </button>
          ))}
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          {!ta && (
            <>
              <button className="icon-btn" title={t("resetChart")} onClick={() => useStore.setState({ chartResetTick: resetTick + 1 })}>
                <IReset />
              </button>
              <button className="icon-btn" title={t("fullscreen")} onClick={() => useStore.setState({ fullscreen: true })}>
                <IFullscreen />
              </button>
              <button
                className="icon-btn"
                title={lang === "hu" ? "Grafikon beállítások" : "Chart options"}
                onClick={(e) => {
                  const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                  setMenu({ x: r.left - 160, y: r.bottom + 4 });
                }}
              >
                <IMore />
              </button>
            </>
          )}
          <div className="seg" role="tablist" data-testid="mode-switch">
            <button className={!ta ? "active" : ""} onClick={() => setPrefs({ mode: "price" })}>{t("priceMode")}</button>
            <button className={ta ? "active" : ""} onClick={() => setPrefs({ mode: "ta" })}>{t("taMode")}</button>
          </div>
        </div>
      </div>
      {menu && <Menu x={menu.x} y={menu.y} items={menuItems} onClose={() => setMenu(null)} />}

      <div className={"chart-wrap" + (fullscreen ? " fullscreen" : "")}>
        {(ta || fullscreen) && (
          <div className="subbar">
            {fullscreen && <b style={{ marginRight: 8 }}>{symbol}</b>}
            <select
              value={ta ? taInterval : "auto"}
              disabled={!ta}
              onChange={(e) => setPrefs({ taInterval: e.target.value as any })}
              title={t("interval")}
            >
              <option value="auto">{t("interval")}: {t("auto")}{hist ? ` (${t(`iv_${hist.interval}` as TKey)})` : ""}</option>
              {INTERVALS.map((iv) => (
                <option key={iv} value={iv}>{t(`iv_${iv}` as TKey)}</option>
              ))}
            </select>
            <select value={chartType} onChange={(e) => setPrefs(ta ? { taChartType: e.target.value as ChartType } : { chartType: e.target.value as ChartType })}>
              {(["area", "line", "candle", "ohlc"] as ChartType[]).map((c) => (
                <option key={c} value={c}>{t(`chart_${c}` as TKey)}</option>
              ))}
            </select>
            <button className={"toggle" + (logScale ? " on" : "")} onClick={() => setPrefs({ logScale: !logScale })}>Log</button>
            <button className={"toggle" + (showVolume ? " on" : "")} onClick={() => setPrefs({ showVolume: !showVolume })}>{t("volume")}</button>
            <button className={"toggle" + (showEvents ? " on" : "")} onClick={() => setPrefs({ showEvents: !showEvents })}>{t("events")}</button>
            <button className="icon-btn" title={t("resetChart")} onClick={() => useStore.setState({ chartResetTick: resetTick + 1 })}>
              <IReset />
            </button>
            <button className="icon-btn" title={t("fullscreen")} onClick={() => useStore.setState({ fullscreen: !fullscreen })}>
              <IFullscreen />
            </button>
            {ta && (
              <div style={{ flexBasis: "100%", marginTop: 4 }}>
                <IndicatorBar />
              </div>
            )}
          </div>
        )}
        <div className={ta ? "ta-layout" : ""}>
          {ta && (
            <div className="tools" role="toolbar" aria-label={t("drawingTools")}>
              {TOOLS.map((tl) => (
                <button
                  key={tl}
                  className={tool === tl ? "active" : ""}
                  title={t(`tool_${tl}` as TKey)}
                  aria-label={t(`tool_${tl}` as TKey)}
                  onClick={() => setTool(tl)}
                  data-tool={tl}
                >
                  {ToolIcons[tl]}
                </button>
              ))}
              <hr />
              <button
                title={t("deleteAllDrawings")}
                onClick={() => {
                  if (!drawings.length || !confirm(t("confirmDeleteAll"))) return;
                  for (const d of drawings) deleteDrawing(d.id);
                }}
              >
                <ITrash />
              </button>
            </div>
          )}
          <PriceChart
            history={hist}
            chartType={chartType}
            logScale={logScale}
            showVolume={showVolume}
            showEvents={showEvents}
            ta={ta}
            indicators={indicators}
            indicatorData={indData}
            drawings={drawings}
            tool={tool}
            onToolDone={() => setTool("cursor")}
            onSaveDrawing={saveDrawing}
            onDeleteDrawing={deleteDrawing}
            resetTick={resetTick}
            lang={lang}
            priceHint={hint}
            loading={loading}
            error={error}
            onNeedOlder={needOlder}
            loadingOlder={loadingOlder}
          />
        </div>
      </div>

      {ta && <AnalysisPanel symbol={symbol} refreshKey={Math.floor(tick / 5)} />}

      <div className="stats" data-testid="stats">
        {STAT_KEYS.filter((s) => stats[s.key] != null).map((s) => (
          <div className="stat" key={s.key}>
            <span className="k">{t(`st_${s.key}` as TKey)}</span>
            <span className="v">{fmtStat(s.key, s.kind)}</span>
          </div>
        ))}
      </div>

      {newsEnabled && <News symbol={symbol} />}
    </div>
  );
}
