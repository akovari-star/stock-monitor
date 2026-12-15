import { useEffect, useMemo, useRef, useState } from "react";
import {
  AreaSeries, BarSeries, CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle,
  PriceScaleMode, TickMarkType, createChart, createSeriesMarkers,
  type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type MouseEventParams,
  type SeriesType, type Time, type UTCTimestamp,
} from "lightweight-charts";
import type { Lang } from "../i18n";
import { translate } from "../i18n";
import { fmtDisplayTime, fmtNum, fmtPct, fmtPrice, priceDigits } from "../format";
import type { ChartType, Drawing, DrawingType, History, IndicatorConfig, Point } from "../types";
import { CloudPrimitive, DrawingsPrimitive, POINTS_NEEDED, type Hit } from "./drawings";
import { TimeAxis } from "./coords";

export type IndicatorData = Record<string, { lines?: Record<string, { t: number; v: number }[]>; levels?: Record<string, number> }>;

export const OSCILLATORS = new Set(["rsi", "macd", "atr", "adx", "stoch", "obv"]);

interface Props {
  history: History | null;
  chartType: ChartType;
  logScale: boolean;
  showVolume: boolean;
  showEvents: boolean;
  ta: boolean;
  indicators: IndicatorConfig[];
  indicatorData: IndicatorData;
  drawings: Drawing[];
  tool: DrawingType | "cursor";
  onToolDone: () => void;
  onSaveDrawing: (d: Drawing) => void;
  onDeleteDrawing: (id: string) => void;
  resetTick: number;
  lang: Lang;
  priceHint?: number | null;
  loading: boolean;
  error: string | null;
  /** called when the user scrolls to the left edge and the history has older bars */
  onNeedOlder?: () => void;
  loadingOlder?: boolean;
}

const GREEN = "#30d158";
const RED = "#ff453a";

const toTime = (t: number) => t as UTCTimestamp;

function newId() {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
}

export function PriceChart(p: Props) {
  const boxRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const mainRef = useRef<ISeriesApi<SeriesType> | null>(null);
  const volRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const baseLineRef = useRef<IPriceLine | null>(null);
  const markersRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const indSeriesRef = useRef<ISeriesApi<SeriesType>[]>([]);
  const fibLinesRef = useRef<IPriceLine[]>([]);
  const cloudRef = useRef<CloudPrimitive | null>(null);
  const axisRef = useRef(new TimeAxis());
  const drawPrim = useRef(new DrawingsPrimitive());
  const [legend, setLegend] = useState<{ t: number; o: number; h: number; l: number; c: number; v: number | null } | null>(null);
  const [indLegend, setIndLegend] = useState<{ label: string; color: string; value: number }[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [popPos, setPopPos] = useState<{ x: number; y: number } | null>(null);
  const [atStart, setAtStart] = useState(false);
  const propsRef = useRef(p);
  propsRef.current = p;
  const olderRequested = useRef(false);
  // older data is only requested after the user has panned/zoomed (not after fitContent)
  const userMoved = useRef(false);
  const prevData = useRef<{ key: string; first: number } | null>(null);

  const intraday = p.history ? ["5m", "15m", "60m"].includes(p.history.interval) : false;
  const digits = p.history?.bars.length ? priceDigits(p.history.last, p.priceHint) : 2;

  // ------------------------------------------------------------- create chart once
  useEffect(() => {
    const el = boxRef.current!;
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#98989d",
        fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', system-ui, sans-serif",
        fontSize: 12,
        attributionLogo: false,
        panes: { separatorColor: "rgba(255,255,255,0.1)", separatorHoverColor: "rgba(255,255,255,0.18)", enableResize: true },
      },
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(255,255,255,0.06)" } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.1, bottom: 0.08 } },
      timeScale: { borderVisible: false, rightOffset: 2, fixLeftEdge: false, lockVisibleTimeRangeOnResize: true },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(255,255,255,0.35)", style: LineStyle.Dashed, labelBackgroundColor: "#3a3a3c" },
        horzLine: { color: "rgba(255,255,255,0.35)", style: LineStyle.Dashed, labelBackgroundColor: "#3a3a3c" },
      },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
    });
    chartRef.current = chart;

    const onMove = (param: MouseEventParams) => {
      const main = mainRef.current;
      if (!main || !param.time) {
        setLegend(null);
        setIndLegend([]);
        return;
      }
      const d: any = param.seriesData.get(main);
      if (!d) return;
      const vol: any = volRef.current ? param.seriesData.get(volRef.current) : null;
      const t = param.time as number;
      const c = d.close ?? d.value;
      setLegend({ t, o: d.open ?? c, h: d.high ?? c, l: d.low ?? c, c, v: vol?.value ?? null });
      const out: { label: string; color: string; value: number }[] = [];
      for (const s of indSeriesRef.current) {
        const v: any = param.seriesData.get(s);
        const o: any = s.options();
        if (v && v.value != null && o.title) out.push({ label: o.title, color: o.color, value: v.value });
      }
      setIndLegend(out);
    };
    chart.subscribeCrosshairMove(onMove);
    return () => {
      chart.unsubscribeCrosshairMove(onMove);
      chart.remove();
      chartRef.current = null;
      mainRef.current = null;
      volRef.current = null;
    };
  }, []);

  // ------------------------------------------------------------- localisation
  useEffect(() => {
    const chart = chartRef.current!;
    const lang = p.lang;
    const loc = lang === "hu" ? "hu-HU" : "en-US";
    const month = new Intl.DateTimeFormat(loc, { month: "short", timeZone: "UTC" });
    const year = new Intl.DateTimeFormat(loc, { year: "numeric", timeZone: "UTC" });
    const day = new Intl.DateTimeFormat(loc, { day: "numeric", month: "short", timeZone: "UTC" });
    const time = new Intl.DateTimeFormat(loc, { hour: "2-digit", minute: "2-digit", timeZone: "UTC" });
    chart.applyOptions({
      localization: {
        locale: loc,
        priceFormatter: (v: number) => fmtNum(v, lang, Math.abs(v) >= 100000 ? 0 : digits),
        timeFormatter: (t: Time) => fmtDisplayTime(t as number, lang, intraday),
      },
      timeScale: {
        timeVisible: intraday,
        secondsVisible: false,
        tickMarkFormatter: (t: Time, type: TickMarkType) => {
          const d = new Date((t as number) * 1000);
          if (type === TickMarkType.Year) return year.format(d);
          if (type === TickMarkType.Month) return month.format(d);
          if (type === TickMarkType.DayOfMonth) return day.format(d);
          return time.format(d);
        },
      },
    });
  }, [p.lang, intraday, digits]);

  // ------------------------------------------------------------- main series
  const bars = p.history?.bars ?? [];
  const up = (p.history?.change ?? 0) >= 0;

  useEffect(() => {
    const chart = chartRef.current!;
    if (mainRef.current) {
      try {
        mainRef.current.detachPrimitive(drawPrim.current);
      } catch {
        /* ignore */
      }
      chart.removeSeries(mainRef.current);
      mainRef.current = null;
      markersRef.current = null;
      baseLineRef.current = null;
      fibLinesRef.current = [];
    }
    const pf = { type: "price" as const, precision: digits, minMove: Math.pow(10, -digits) };
    let s: ISeriesApi<SeriesType>;
    if (p.chartType === "candle") {
      s = chart.addSeries(CandlestickSeries, {
        upColor: GREEN, downColor: RED, borderUpColor: GREEN, borderDownColor: RED, wickUpColor: GREEN, wickDownColor: RED,
        priceFormat: pf, priceLineVisible: false,
      });
    } else if (p.chartType === "ohlc") {
      s = chart.addSeries(BarSeries, { upColor: GREEN, downColor: RED, thinBars: false, priceFormat: pf, priceLineVisible: false });
    } else if (p.chartType === "line") {
      s = chart.addSeries(LineSeries, { color: up ? GREEN : RED, lineWidth: 2, priceFormat: pf, priceLineVisible: false, lastValueVisible: true, crosshairMarkerRadius: 4 });
    } else {
      s = chart.addSeries(AreaSeries, {
        lineColor: up ? GREEN : RED,
        topColor: up ? "rgba(48,209,88,0.28)" : "rgba(255,69,58,0.28)",
        bottomColor: up ? "rgba(48,209,88,0.0)" : "rgba(255,69,58,0.0)",
        lineWidth: 2, priceFormat: pf, priceLineVisible: false, crosshairMarkerRadius: 4,
      });
    }
    mainRef.current = s;
    s.attachPrimitive(drawPrim.current);
    // data set by the data effect below
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.chartType, digits]);

  // data + colors + baseline + markers
  useEffect(() => {
    const chart = chartRef.current!;
    const s = mainRef.current;
    if (!s) return;
    // older bars prepended (scroll-back): remember the view to keep it in place
    const curKey = p.history ? `${p.history.symbol}|${p.history.range}|${p.history.interval}` : "";
    const prev = prevData.current;
    const keepRange = prev && prev.key === curKey && bars.length && bars[0].t < prev.first
      ? chart.timeScale().getVisibleLogicalRange()
      : null;
    const ohlc = p.chartType === "candle" || p.chartType === "ohlc";
    if (ohlc) s.setData(bars.map((b) => ({ time: toTime(b.t), open: b.o, high: b.h, low: b.l, close: b.c })) as any);
    else s.setData(bars.map((b) => ({ time: toTime(b.t), value: b.c })) as any);
    if (p.chartType === "area")
      s.applyOptions({
        lineColor: up ? GREEN : RED,
        topColor: up ? "rgba(48,209,88,0.28)" : "rgba(255,69,58,0.28)",
        bottomColor: up ? "rgba(48,209,88,0.0)" : "rgba(255,69,58,0.0)",
      } as any);
    if (p.chartType === "line") s.applyOptions({ color: up ? GREEN : RED } as any);

    // previous close / period start reference line (Apple style dotted line)
    if (baseLineRef.current) {
      s.removePriceLine(baseLineRef.current);
      baseLineRef.current = null;
    }
    if (p.history && !p.ta && bars.length) {
      baseLineRef.current = s.createPriceLine({
        price: p.history.base, color: "rgba(152,152,157,0.6)", lineWidth: 1, lineStyle: LineStyle.Dotted,
        axisLabelVisible: false, title: "",
      });
    }

    // dividends / splits
    if (!markersRef.current) markersRef.current = createSeriesMarkers(s, []);
    const ms: any[] = [];
    if (p.showEvents && p.history && bars.length) {
      const times = bars.map((b) => b.t);
      const place = (t: number) => {
        // bar containing the event date
        let lo = 0;
        let hi = times.length - 1;
        if (t < times[0] || t > times[hi] + 86400 * 31) return null;
        while (lo < hi) {
          const mid = (lo + hi + 1) >> 1;
          if (times[mid] <= t + 86399) lo = mid;
          else hi = mid - 1;
        }
        return times[lo];
      };
      for (const d of p.history.events.dividends) {
        const t = place(d.t);
        if (t != null && t >= p.history.visible_from)
          ms.push({ time: toTime(t), position: "belowBar", color: "#0a84ff", shape: "circle", size: 0.6, text: "D", id: `d${d.t}` });
      }
      for (const sp of p.history.events.splits) {
        const t = place(sp.t);
        if (t != null)
          ms.push({ time: toTime(t), position: "aboveBar", color: "#ff9f0a", shape: "arrowDown", text: `${sp.num}:${sp.den}`, id: `s${sp.t}` });
      }
      ms.sort((a, b) => a.time - b.time);
    }
    markersRef.current.setMarkers(ms);

    // volume
    if (p.showVolume && bars.some((b) => b.v)) {
      if (!volRef.current) {
        volRef.current = chart.addSeries(HistogramSeries, { priceFormat: { type: "volume" }, priceScaleId: "vol", lastValueVisible: false, priceLineVisible: false }, 0);
        volRef.current.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      }
      volRef.current.setData(
        bars.map((b, i) => ({
          time: toTime(b.t),
          value: b.v ?? 0,
          color: (i > 0 ? b.c >= bars[i - 1].c : b.c >= b.o) ? "rgba(48,209,88,0.35)" : "rgba(255,69,58,0.35)",
        })),
      );
    } else if (volRef.current) {
      chart.removeSeries(volRef.current);
      volRef.current = null;
    }
    axisRef.current.setTimes(bars.map((b) => b.t));
    drawPrim.current.axis = axisRef.current;
    drawPrim.current.update();
    if (keepRange && prev) {
      let added = 0;
      while (added < bars.length && bars[added].t < prev.first) added++;
      chart.timeScale().setVisibleLogicalRange({ from: keepRange.from + added, to: keepRange.to + added });
    }
    prevData.current = bars.length ? { key: curKey, first: bars[0].t } : null;
    olderRequested.current = false;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.history, p.chartType, p.showVolume, p.showEvents, p.ta, digits]);

  // fit on new dataset / reset
  const dataKey = p.history ? `${p.history.symbol}|${p.history.range}|${p.history.interval}` : "";
  useEffect(() => {
    const chart = chartRef.current!;
    if (!bars.length) return;
    userMoved.current = false;
    chart.timeScale().fitContent();
    chart.priceScale("right").applyOptions({ autoScale: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dataKey, p.resetTick, p.ta]);

  useEffect(() => {
    chartRef.current!.priceScale("right").applyOptions({ mode: p.logScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal });
  }, [p.logScale]);

  // ------------------------------------------------------------- indicators
  useEffect(() => {
    const chart = chartRef.current!;
    const main = mainRef.current;
    for (const s of indSeriesRef.current) chart.removeSeries(s);
    indSeriesRef.current = [];
    if (main) for (const l of fibLinesRef.current) main.removePriceLine(l);
    fibLinesRef.current = [];
    cloudRef.current = null;
    if (!p.ta || !main) {
      return;
    }
    let pane = 0;
    const lw = (w: number) => Math.max(1, Math.min(4, Math.round(w))) as 1 | 2 | 3 | 4;
    const add = (paneIdx: number, title: string, color: string, width: number, data?: { t: number; v: number }[], extra: any = {}) => {
      const s = chart.addSeries(LineSeries, {
        color, lineWidth: lw(width), title, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
        priceFormat: { type: "price", precision: extra.precision ?? digits, minMove: Math.pow(10, -(extra.precision ?? digits)) },
        ...extra.opts,
      }, paneIdx);
      s.setData((data ?? []).map((x) => ({ time: toTime(x.t), value: x.v })));
      indSeriesRef.current.push(s);
      return s;
    };
    let allTimes: number[] | null = null;
    for (const cfg of p.indicators) {
      if (!cfg.visible) continue;
      const d = p.indicatorData[cfg.id];
      if (!d) continue;
      const L = d.lines ?? {};
      const label = indicatorLabel(cfg);
      switch (cfg.kind) {
        case "sma":
        case "ema":
        case "vwap":
          add(0, label, cfg.color, cfg.width, L.value);
          break;
        case "bb":
          add(0, label + " ↑", cfg.color, cfg.width, L.upper);
          add(0, label + " ·", cfg.color, 1, L.mid, { opts: { lineStyle: LineStyle.Dashed } });
          add(0, label + " ↓", cfg.color, cfg.width, L.lower);
          break;
        case "ichimoku": {
          add(0, "Tenkan", cfg.color, cfg.width, L.tenkan);
          add(0, "Kijun", "#ff453a", cfg.width, L.kijun);
          const sa = add(0, "Span A", "rgba(48,209,88,0.7)", 1, L.span_a);
          add(0, "Span B", "rgba(255,69,58,0.7)", 1, L.span_b);
          add(0, "Chikou", "rgba(152,152,157,0.8)", 1, L.chikou);
          const cloud = new CloudPrimitive(axisRef.current);
          sa.attachPrimitive(cloud);
          cloud.setData(L.span_a ?? [], L.span_b ?? []);
          cloudRef.current = cloud;
          const future = (L.span_a ?? []).map((x) => x.t).filter((t) => bars.length && t > bars[bars.length - 1].t);
          if (future.length) allTimes = [...bars.map((b) => b.t), ...future];
          break;
        }
        case "fib": {
          const lv = d.levels ?? {};
          for (const [k, v] of Object.entries(lv)) {
            if (k.startsWith("_")) continue;
            fibLinesRef.current.push(
              main.createPriceLine({ price: v, color: cfg.color, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: `Fib ${k}` }),
            );
          }
          break;
        }
        default: {
          if (!OSCILLATORS.has(cfg.kind)) break;
          pane += 1;
          const pi = pane;
          if (cfg.kind === "rsi") {
            const s = add(pi, label, cfg.color, cfg.width, L.value, { precision: 1 });
            s.createPriceLine({ price: 70, color: "rgba(255,69,58,0.5)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
            s.createPriceLine({ price: 30, color: "rgba(48,209,88,0.5)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
          } else if (cfg.kind === "macd") {
            const h = chart.addSeries(HistogramSeries, { title: "", priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "price", precision: digits + 1, minMove: Math.pow(10, -(digits + 1)) } }, pi);
            h.setData((L.hist ?? []).map((x) => ({ time: toTime(x.t), value: x.v, color: x.v >= 0 ? "rgba(48,209,88,0.55)" : "rgba(255,69,58,0.55)" })));
            indSeriesRef.current.push(h);
            add(pi, label, cfg.color, cfg.width, L.macd, { precision: digits + 1 });
            add(pi, "Signal", "#ff9f0a", Math.max(1, cfg.width - 1), L.signal, { precision: digits + 1 });
          } else if (cfg.kind === "adx") {
            add(pi, label, cfg.color, cfg.width, L.adx, { precision: 1 });
            add(pi, "+DI", "rgba(48,209,88,0.8)", 1, L.plus_di, { precision: 1 });
            add(pi, "−DI", "rgba(255,69,58,0.8)", 1, L.minus_di, { precision: 1 });
          } else if (cfg.kind === "stoch") {
            const s = add(pi, label + " %K", cfg.color, cfg.width, L.k, { precision: 1 });
            add(pi, "%D", "#ff9f0a", Math.max(1, cfg.width - 1), L.d, { precision: 1 });
            s.createPriceLine({ price: 80, color: "rgba(255,69,58,0.5)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
            s.createPriceLine({ price: 20, color: "rgba(48,209,88,0.5)", lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
          } else if (cfg.kind === "obv") {
            add(pi, label, cfg.color, cfg.width, L.value, { precision: 0, opts: { priceFormat: { type: "volume" } } });
          } else {
            add(pi, label, cfg.color, cfg.width, L.value);
          }
        }
      }
    }
    // pane heights
    const panes = chart.panes();
    const total = boxRef.current?.clientHeight ?? 600;
    if (panes.length > 1) {
      const oscH = Math.max(80, Math.min(140, Math.floor((total * 0.45) / (panes.length - 1))));
      for (let i = 1; i < panes.length; i++) panes[i].setHeight(oscH);
      panes[0].setHeight(Math.max(200, total - oscH * (panes.length - 1)));
    }
    if (allTimes) {
      axisRef.current.setTimes(Array.from(new Set(allTimes as number[])).sort((a, b) => a - b));
    }
    drawPrim.current.update();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.ta, p.indicators, p.indicatorData, p.chartType, digits]);

  // ------------------------------------------------------------- drawings sync
  useEffect(() => {
    const prim = drawPrim.current;
    prim.drawings = p.ta ? p.drawings.map((d) => ({ ...d, points: d.points.map((q) => ({ ...q })) })) : [];
    prim.fmtPrice = (v) => fmtNum(v, p.lang, digits);
    prim.fmtPct = (v) => fmtPct(v, p.lang);
    if (!p.ta) {
      prim.preview = null;
      prim.selectedId = null;
      setSelected(null);
    }
    prim.update();
  }, [p.drawings, p.ta, p.lang, digits]);

  // interaction controller
  useEffect(() => {
    const el = boxRef.current!;
    const prim = drawPrim.current;
    let drag: null | { hit: Hit; start: Point; orig: Drawing; startXY: [number, number]; moved: boolean } = null;
    let createDown: [number, number] | null = null;

    const local = (e: MouseEvent): [number, number] | null => {
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left;
      const y = e.clientY - r.top;
      const chart = chartRef.current;
      if (!chart) return null;
      const pane0 = chart.panes()[0]?.getHeight() ?? r.height;
      const w = chart.timeScale().width();
      if (y < 0 || y > pane0 || x < 0 || x > w) return null;
      return [x, y];
    };
    const stop = (e: Event) => {
      e.stopPropagation();
      e.preventDefault();
    };
    const updatePop = () => {
      const d = prim.drawings.find((x) => x.id === prim.selectedId);
      if (!d) return setPopPos(null);
      const pt = d.points[d.points.length - 1];
      const x = prim.xOf(pt.t);
      const y = prim.yOf(pt.p);
      setPopPos({ x: Math.max(4, Math.min((x ?? 60) + 10, el.clientWidth - 220)), y: Math.max(4, (y ?? 40) - 40) });
    };
    const select = (id: string | null) => {
      prim.selectedId = id;
      setSelected(id);
      prim.update();
      updatePop();
    };

    const finishPreview = () => {
      const d = prim.preview;
      if (!d) return;
      prim.preview = null;
      if (d.type === "text") {
        const txt = prompt(translate(propsRef.current.lang, "enterText"), "");
        if (!txt) {
          prim.update();
          propsRef.current.onToolDone();
          return;
        }
        d.text = txt.slice(0, 200);
      }
      propsRef.current.onSaveDrawing(d);
      propsRef.current.onToolDone();
      setTimeout(() => select(d.id), 0);
    };

    const onDown = (e: MouseEvent) => {
      const P = propsRef.current;
      if (!P.ta || e.button !== 0) return;
      const xy = local(e);
      if (!xy) return;
      const pt = prim.pointAt(xy[0], xy[1]);
      if (!pt) return;
      if (P.tool !== "cursor") {
        stop(e);
        const need = POINTS_NEEDED[P.tool];
        if (!prim.preview) {
          prim.preview = { id: newId(), type: P.tool, points: [pt], color: defaultColor(P.tool), width: 1.5 };
          if (need === 1) return finishPreview();
          prim.preview.points.push({ ...pt });
          createDown = xy;
        } else {
          prim.preview.points[prim.preview.points.length - 1] = pt;
          if (prim.preview.points.length >= need) return finishPreview();
          prim.preview.points.push({ ...pt });
        }
        prim.update();
        return;
      }
      const hit = prim.hit(xy[0], xy[1]);
      if (hit) {
        stop(e);
        const orig = prim.drawings.find((d) => d.id === hit.id)!;
        select(hit.id);
        drag = { hit, start: pt, orig: JSON.parse(JSON.stringify(orig)), startXY: xy, moved: false };
      } else if (prim.selectedId) {
        select(null);
      }
    };

    const onMove = (e: MouseEvent) => {
      const P = propsRef.current;
      if (!P.ta) return;
      const r = el.getBoundingClientRect();
      const xy: [number, number] = [e.clientX - r.left, e.clientY - r.top];
      if (prim.preview) {
        const pt = prim.pointAt(xy[0], xy[1]);
        if (pt) {
          prim.preview.points[prim.preview.points.length - 1] = pt;
          prim.update();
        }
        return;
      }
      if (drag) {
        stop(e);
        const pt = prim.pointAt(xy[0], xy[1]);
        if (!pt) return;
        drag.moved = drag.moved || Math.hypot(xy[0] - drag.startXY[0], xy[1] - drag.startXY[1]) > 2;
        const d = prim.drawings.find((x) => x.id === drag!.hit.id);
        if (!d) return;
        if (drag.hit.part === "body") {
          const dl = prim.axis.logicalOf(pt.t) - prim.axis.logicalOf(drag.start.t);
          const dp = pt.p - drag.start.p;
          d.points = drag.orig.points.map((q) => ({ t: prim.axis.timeOf(prim.axis.logicalOf(q.t) + dl), p: q.p + dp }));
        } else {
          d.points = drag.orig.points.map((q, i) => (i === drag!.hit.part ? pt : q));
        }
        prim.update();
        updatePop();
        return;
      }
      // hover cursor
      const lxy = local(e);
      if (lxy && P.tool === "cursor") {
        const h = prim.hit(lxy[0], lxy[1]);
        el.style.cursor = h ? (h.part === "body" ? "move" : "grab") : "";
      } else if (P.tool !== "cursor") el.style.cursor = "crosshair";
    };

    const onUp = (e: MouseEvent) => {
      if (prim.preview && createDown) {
        const r = el.getBoundingClientRect();
        const moved = Math.hypot(e.clientX - r.left - createDown[0], e.clientY - r.top - createDown[1]) > 6;
        createDown = null;
        if (moved) {
          // drag-to-create: release acts as the next click
          const pt = prim.pointAt(e.clientX - r.left, e.clientY - r.top);
          if (pt) {
            prim.preview.points[prim.preview.points.length - 1] = pt;
            if (prim.preview.points.length >= POINTS_NEEDED[prim.preview.type]) finishPreview();
            else {
              prim.preview.points.push({ ...pt });
              prim.update();
            }
          }
        }
        return;
      }
      if (drag) {
        const d = prim.drawings.find((x) => x.id === drag!.hit.id);
        if (d && drag.moved) propsRef.current.onSaveDrawing({ ...d, points: d.points.map((q) => ({ ...q })) });
        drag = null;
      }
    };

    const onDbl = (e: MouseEvent) => {
      if (!propsRef.current.ta) return;
      const xy = local(e);
      if (!xy) return;
      const h = prim.hit(xy[0], xy[1]);
      if (!h) return;
      const d = prim.drawings.find((x) => x.id === h.id);
      if (d?.type === "text") {
        stop(e);
        const txt = prompt(translate(propsRef.current.lang, "enterText"), d.text ?? "");
        if (txt != null) propsRef.current.onSaveDrawing({ ...d, text: txt.slice(0, 200) });
      }
    };

    const onKey = (e: KeyboardEvent) => {
      const tag = (document.activeElement as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (e.key === "Escape") {
        if (prim.preview) {
          prim.preview = null;
          prim.update();
          propsRef.current.onToolDone();
        } else if (prim.selectedId) select(null);
      }
      if ((e.key === "Delete" || e.key === "Backspace") && prim.selectedId && propsRef.current.ta) {
        e.preventDefault();
        propsRef.current.onDeleteDrawing(prim.selectedId);
        select(null);
      }
    };

    const onUser = () => {
      userMoved.current = true;
    };
    el.addEventListener("mousedown", onUser, true);
    el.addEventListener("wheel", onUser, { capture: true, passive: true });
    el.addEventListener("touchstart", onUser, { capture: true, passive: true });
    el.addEventListener("mousedown", onDown, true);
    window.addEventListener("mousemove", onMove, true);
    window.addEventListener("mouseup", onUp, true);
    el.addEventListener("dblclick", onDbl, true);
    window.addEventListener("keydown", onKey);
    const ts = chartRef.current!.timeScale();
    const onRange = (lr: { from: number; to: number } | null) => {
      updatePop();
      const cur = propsRef.current;
      const near = !!lr && lr.from < 3;
      setAtStart(near && !cur.history?.has_more && !!cur.history?.bars.length);
      if (near && userMoved.current && cur.history?.has_more && cur.onNeedOlder && !cur.loadingOlder && !olderRequested.current) {
        olderRequested.current = true;
        cur.onNeedOlder();
      }
    };
    ts.subscribeVisibleLogicalRangeChange(onRange);
    return () => {
      el.removeEventListener("mousedown", onUser, true);
      el.removeEventListener("wheel", onUser, true);
      el.removeEventListener("touchstart", onUser, true);
      el.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("mousemove", onMove, true);
      window.removeEventListener("mouseup", onUp, true);
      el.removeEventListener("dblclick", onDbl, true);
      window.removeEventListener("keydown", onKey);
      ts.unsubscribeVisibleLogicalRangeChange(onRange);
    };
  }, []);

  // cancel half-finished drawing when tool changes
  useEffect(() => {
    if (drawPrim.current.preview && p.tool === "cursor") {
      drawPrim.current.preview = null;
      drawPrim.current.update();
    }
    if (boxRef.current) boxRef.current.style.cursor = p.tool !== "cursor" && p.ta ? "crosshair" : "";
  }, [p.tool, p.ta]);

  // ------------------------------------------------------------- legend
  const last = bars.length ? bars[bars.length - 1] : null;
  const lg = legend ?? (last ? { t: last.t, o: last.o, h: last.h, l: last.l, c: last.c, v: last.v } : null);
  const t = (k: any) => translate(p.lang, k);
  const selDrawing = p.drawings.find((d) => d.id === selected);
  const chg = lg && p.history ? ((lg.c / p.history.base) - 1) * 100 : null;

  const legendEl = useMemo(() => {
    if (!lg) return null;
    return (
      <div className="legend">
        <span>{fmtDisplayTime(lg.t, p.lang, intraday)}</span>
        {(p.ta || p.chartType === "candle" || p.chartType === "ohlc") ? (
          <>
            <span>O <b>{fmtPrice(lg.o, p.lang, p.priceHint)}</b></span>
            <span>H <b>{fmtPrice(lg.h, p.lang, p.priceHint)}</b></span>
            <span>L <b>{fmtPrice(lg.l, p.lang, p.priceHint)}</b></span>
            <span>C <b>{fmtPrice(lg.c, p.lang, p.priceHint)}</b></span>
          </>
        ) : (
          <span><b>{fmtPrice(lg.c, p.lang, p.priceHint)}</b></span>
        )}
        {chg != null && <span className={chg >= 0 ? "up" : "down"}>{fmtPct(chg, p.lang)}</span>}
        {lg.v ? <span>V <b>{new Intl.NumberFormat(p.lang === "hu" ? "hu-HU" : "en-US", { notation: "compact" }).format(lg.v)}</b></span> : null}
        {indLegend.map((x, i) => (
          <span className="li" key={i}>
            <span className="sw" style={{ background: x.color }} />
            {x.label} <b>{fmtNum(x.value, p.lang, Math.abs(x.value) < 10 ? 2 : Math.abs(x.value) > 1e5 ? 0 : digits)}</b>
          </span>
        ))}
      </div>
    );
  }, [lg, indLegend, p.lang, p.ta, p.chartType, intraday, chg, digits, p.priceHint]);

  return (
    <div className={"chart-box" + (p.ta ? " ta" : "")} data-testid="chart">
      {legendEl}
      <div ref={boxRef} style={{ position: "absolute", inset: 0, top: 20 }} />
      {p.loading && !bars.length && <div className="chart-msg">{t("loading")}</div>}
      {p.loadingOlder && <div className="chart-edge-msg">{t("loadingOlder")}</div>}
      {!p.loadingOlder && atStart && <div className="chart-edge-msg">{t("noOlderData")}</div>}
      {p.error && !bars.length && <div className="chart-msg">{p.error}</div>}
      {!p.loading && !p.error && p.history && !bars.length && <div className="chart-msg">{t("noData")}</div>}
      {selDrawing && popPos && p.ta && (
        <div className="draw-pop" style={{ left: popPos.x, top: popPos.y + 20 }}>
          <input
            type="color"
            value={selDrawing.color}
            onChange={(e) => p.onSaveDrawing({ ...selDrawing, color: e.target.value })}
            title={t("color")}
          />
          <select
            value={selDrawing.width}
            onChange={(e) => p.onSaveDrawing({ ...selDrawing, width: Number(e.target.value) })}
            style={{ background: "transparent", border: 0, fontSize: 12 }}
            title={t("lineWidth")}
          >
            {[1, 1.5, 2, 3, 4].map((w) => (
              <option key={w} value={w}>{w}px</option>
            ))}
          </select>
          {selDrawing.type === "text" && (
            <button
              onClick={() => {
                const txt = prompt(t("enterText"), selDrawing.text ?? "");
                if (txt != null) p.onSaveDrawing({ ...selDrawing, text: txt.slice(0, 200) });
              }}
            >
              Aa
            </button>
          )}
          <button onClick={() => { p.onDeleteDrawing(selDrawing.id); setSelected(null); drawPrim.current.selectedId = null; }}>
            {t("delete")}
          </button>
        </div>
      )}
    </div>
  );
}

function defaultColor(tool: DrawingType): string {
  switch (tool) {
    case "zone": return "#ff9f0a";
    case "measure": return "#30d158";
    case "text": return "#ffd60a";
    case "fib": return "#0a84ff";
    default: return "#0a84ff";
  }
}

export function indicatorLabel(cfg: IndicatorConfig): string {
  const pr = cfg.params;
  switch (cfg.kind) {
    case "sma": return `SMA ${pr.period}`;
    case "ema": return `EMA ${pr.period}`;
    case "rsi": return `RSI ${pr.period}`;
    case "macd": return `MACD ${pr.fast},${pr.slow},${pr.signal}`;
    case "bb": return `BB ${pr.period},${pr.stddev}`;
    case "atr": return `ATR ${pr.period}`;
    case "adx": return `ADX ${pr.period}`;
    case "stoch": return `Stoch ${pr.k},${pr.d},${pr.smooth}`;
    case "vwap": return "VWAP";
    case "obv": return "OBV";
    case "ichimoku": return `Ichimoku ${pr.tenkan},${pr.kijun},${pr.senkou}`;
    case "fib": return "Fibonacci";
  }
}
