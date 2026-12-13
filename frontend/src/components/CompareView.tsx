import { useEffect, useMemo, useRef, useState } from "react";
import {
  ColorType, CrosshairMode, LineSeries, LineStyle, createChart, type IChartApi, type ISeriesApi, type Time, type UTCTimestamp,
} from "lightweight-charts";
import { api, enc } from "../api";
import { fmtDisplayTime, fmtNum, fmtPct } from "../format";
import { useT, type TKey } from "../i18n";
import { activeWatchlist, useStore } from "../store";
import type { CompareResult, SearchHit } from "../types";
import { IChevronLeft, IX } from "./icons";
import { RANGES } from "./InstrumentView";

const COLORS = ["#0a84ff", "#ff9f0a", "#30d158", "#bf5af2", "#ff375f", "#64d2ff", "#ffd60a", "#ac8e68"];

export function CompareView() {
  const t = useT();
  const lang = useStore((s) => s.lang);
  const cmp = useStore((s) => s.compare);
  const setPrefs = useStore((s) => s.setPrefs);
  const [data, setData] = useState<CompareResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Line">[]>([]);
  const [hover, setHover] = useState<{ t: number; vals: number[] } | null>(null);

  const update = (p: Partial<typeof cmp>) => setPrefs({ compare: { ...cmp, ...p } });

  useEffect(() => {
    if (!cmp.symbols.length) {
      setData(null);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    setErr(null);
    const qs = new URLSearchParams({ symbols: cmp.symbols.join(","), range: cmp.range, mode: cmp.mode, adjusted: String(cmp.adjusted) });
    if (cmp.currency) qs.set("currency", cmp.currency);
    api
      .get<CompareResult>(`/api/compare?${qs}`, ctrl.signal)
      .then((r) => {
        setData(r);
        setLoading(false);
      })
      .catch((e) => {
        if (e.name === "AbortError") return;
        setErr(e.message);
        setLoading(false);
      });
    return () => ctrl.abort();
  }, [cmp.symbols.join(","), cmp.range, cmp.mode, cmp.currency, cmp.adjusted]);

  useEffect(() => {
    const chart = createChart(boxRef.current!, {
      autoSize: true,
      layout: { background: { type: ColorType.Solid, color: "transparent" }, textColor: "#98989d", attributionLogo: false,
        fontFamily: "-apple-system, BlinkMacSystemFont, system-ui, sans-serif" },
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(255,255,255,0.06)" } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      crosshair: { mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(255,255,255,0.35)", style: LineStyle.Dashed, labelBackgroundColor: "#3a3a3c" },
        horzLine: { color: "rgba(255,255,255,0.35)", style: LineStyle.Dashed, labelBackgroundColor: "#3a3a3c" } },
    });
    chartRef.current = chart;
    chart.subscribeCrosshairMove((param) => {
      if (!param.time) return setHover(null);
      setHover({ t: param.time as number, vals: seriesRef.current.map((s) => (param.seriesData.get(s) as any)?.value) });
    });
    return () => chart.remove();
  }, []);

  useEffect(() => {
    const chart = chartRef.current!;
    for (const s of seriesRef.current) chart.removeSeries(s);
    seriesRef.current = [];
    if (!data) return;
    const intraday = data.range === "1D" || data.range === "1W";
    chart.applyOptions({
      timeScale: { timeVisible: intraday },
      localization: {
        priceFormatter: (v: number) => (data.mode === "pct" ? fmtPct(v, lang) : fmtNum(v, lang, 2)),
        timeFormatter: (x: Time) => fmtDisplayTime(x as number, lang, intraday),
      },
    });
    data.series.forEach((s, i) => {
      const ls = chart.addSeries(LineSeries, { color: COLORS[cmp.symbols.indexOf(s.symbol) % COLORS.length], lineWidth: 2, priceLineVisible: false, title: s.symbol });
      ls.setData(s.points.map((p) => ({ time: p.t as UTCTimestamp, value: p.v })));
      seriesRef.current.push(ls);
      if (i === 0 && data.mode !== "price") {
        ls.createPriceLine({ price: data.mode === "pct" ? 0 : 100, color: "rgba(152,152,157,0.5)", lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: false, title: "" });
      }
    });
    chart.timeScale().fitContent();
  }, [data, lang]);

  return (
    <div className="main-inner" data-testid="compare-view">
      <button className="back-btn" onClick={() => useStore.setState({ mobileDetail: false })}>
        <IChevronLeft /> {t("watchlist")}
      </button>
      <div className="inst-head">
        <div className="inst-title">
          <h1>{t("compare")}</h1>
        </div>
        <button className="toggle" onClick={() => useStore.setState({ view: "instrument" })}>{t("backToInstrument")}</button>
      </div>
      <div className="cmp-chips">
        {cmp.symbols.map((s, i) => (
          <span className="cmp-chip" key={s}>
            <span className="sw" style={{ background: COLORS[i % COLORS.length] }} />
            {s}
            <button aria-label={t("remove")} onClick={() => update({ symbols: cmp.symbols.filter((x) => x !== s) })}>
              <IX />
            </button>
          </span>
        ))}
        {cmp.symbols.length < 8 && <AddSymbol onAdd={(s) => !cmp.symbols.includes(s) && update({ symbols: [...cmp.symbols, s] })} />}
      </div>
      <div className="toolbar" style={{ marginTop: 4 }}>
        <div className="ranges">
          {RANGES.map((r) => (
            <button key={r} className={cmp.range === r ? "active" : ""} onClick={() => update({ range: r })}>
              {t(`range_${r}` as TKey)}
            </button>
          ))}
        </div>
        <div className="subbar" style={{ margin: 0 }}>
          <div className="seg">
            {(["price", "pct", "norm100"] as const).map((m) => (
              <button key={m} className={cmp.mode === m ? "active" : ""} onClick={() => update({ mode: m })}>
                {t(`cmp_${m}` as TKey)}
              </button>
            ))}
          </div>
          <select value={cmp.currency ?? ""} onChange={(e) => update({ currency: e.target.value || null })} title={t("currency")}>
            <option value="">{t("currency")}: {t("original")}</option>
            {["EUR", "USD", "CHF", "HUF"].map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
          <label className="check">
            <input type="checkbox" checked={cmp.adjusted} onChange={(e) => update({ adjusted: e.target.checked })} />
            {t("adjusted")}
          </label>
        </div>
      </div>
      <div className="chart-box" style={{ height: 460 }}>
        <div className="legend">
          {hover && <span>{fmtDisplayTime(hover.t, lang, data?.range === "1D" || data?.range === "1W")}</span>}
          {data?.series.map((s, i) => {
            const v = hover ? hover.vals[i] : s.points[s.points.length - 1]?.v;
            return (
              <span className="li" key={s.symbol}>
                <span className="sw" style={{ background: COLORS[cmp.symbols.indexOf(s.symbol) % COLORS.length] }} />
                {s.symbol} <b>{v == null ? "–" : data.mode === "pct" ? fmtPct(v, lang) : fmtNum(v, lang, 2)}</b>
              </span>
            );
          })}
        </div>
        <div ref={boxRef} style={{ position: "absolute", inset: 0, top: 20 }} />
        {loading && !data && <div className="chart-msg">{t("loading")}</div>}
        {err && <div className="chart-msg">{err}</div>}
      </div>
      {data && (
        <table className="cmp-table">
          <thead>
            <tr>
              <th>Ticker</th>
              <th>{t("currency")}</th>
              <th>{lang === "hu" ? "Kezdő" : "Start"}</th>
              <th>{lang === "hu" ? "Utolsó" : "Last"}</th>
              <th>{lang === "hu" ? "Hozam" : "Return"}</th>
            </tr>
          </thead>
          <tbody>
            {data.series.map((s) => (
              <tr key={s.symbol}>
                <td>
                  <b>{s.symbol}</b> <span className="muted">{s.name}</span>
                </td>
                <td>{s.currency}{s.orig_currency && s.orig_currency !== s.currency ? <span className="muted"> ({s.orig_currency})</span> : null}</td>
                <td>{fmtNum(s.first, lang, 2)}</td>
                <td>{fmtNum(s.last, lang, 2)}</td>
                <td className={s.change_pct >= 0 ? "up" : "down"}>{fmtPct(s.change_pct, lang)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {data?.notes?.length ? <p className="muted small">{data.notes.join(" · ")}</p> : null}
      {data?.stale && <p className="warn">⚠ {t("staleData")}</p>}
    </div>
  );
}

function AddSymbol({ onAdd }: { onAdd: (s: string) => void }) {
  const t = useT();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const wl = useStore(activeWatchlist);
  const watch = useMemo(() => wl?.items.map((i) => i.symbol) ?? [], [wl]);
  useEffect(() => {
    if (!q.trim()) return setHits([]);
    const ctrl = new AbortController();
    const h = setTimeout(() => {
      const local = watch.filter((s) => s.toLowerCase().includes(q.toLowerCase())).map((s) => ({ symbol: s, name: "", exchange: "", type: "" }));
      setHits(local);
      api.get<SearchHit[]>(`/api/search?q=${enc(q.trim())}`, ctrl.signal).then((r) => {
        const seen = new Set(local.map((x) => x.symbol));
        setHits([...local, ...r.filter((x) => !seen.has(x.symbol))].slice(0, 10));
      }).catch(() => undefined);
    }, 200);
    return () => {
      clearTimeout(h);
      ctrl.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);
  return (
    <div className="cmp-add">
      <input
        value={q}
        placeholder={"+ " + t("compareAdd")}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && q.trim()) {
            onAdd((hits[0]?.symbol ?? q.trim()).toUpperCase());
            setQ("");
          }
          if (e.key === "Escape") setQ("");
        }}
      />
      {hits.length > 0 && (
        <div className="dd">
          {hits.map((h) => (
            <div
              key={h.symbol}
              className="result"
              onClick={() => {
                onAdd(h.symbol);
                setQ("");
              }}
            >
              <div style={{ minWidth: 0 }}>
                <div className="sym">{h.symbol}</div>
                <div className="nm">{[h.name, h.exchange].filter(Boolean).join(" · ")}</div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
