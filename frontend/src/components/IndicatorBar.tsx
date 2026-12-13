import { useState } from "react";
import { indicatorLabel } from "../chart/PriceChart";
import { useT } from "../i18n";
import { useStore } from "../store";
import type { IndicatorConfig, IndicatorKind } from "../types";
import { IEye, IPlus, IX } from "./icons";
import { Menu, Popover, type MenuItem } from "./Menu";

export const PARAMS: Record<IndicatorKind, { key: string; label: string; def: number; step?: number }[]> = {
  sma: [{ key: "period", label: "period", def: 20 }],
  ema: [{ key: "period", label: "period", def: 20 }],
  rsi: [{ key: "period", label: "period", def: 14 }],
  macd: [
    { key: "fast", label: "fast", def: 12 },
    { key: "slow", label: "slow", def: 26 },
    { key: "signal", label: "Signal", def: 9 },
  ],
  bb: [
    { key: "period", label: "period", def: 20 },
    { key: "stddev", label: "σ", def: 2, step: 0.1 },
  ],
  atr: [{ key: "period", label: "period", def: 14 }],
  adx: [{ key: "period", label: "period", def: 14 }],
  stoch: [
    { key: "k", label: "%K", def: 14 },
    { key: "d", label: "%D", def: 3 },
    { key: "smooth", label: "Smooth", def: 3 },
  ],
  vwap: [],
  obv: [],
  ichimoku: [
    { key: "tenkan", label: "Tenkan", def: 9 },
    { key: "kijun", label: "Kijun", def: 26 },
    { key: "senkou", label: "Senkou B", def: 52 },
  ],
  fib: [],
};

const PALETTE = ["#0a84ff", "#ff9f0a", "#bf5af2", "#30d158", "#ff375f", "#64d2ff", "#ffd60a", "#ac8e68"];

const PRESETS: { label: string; kind: IndicatorKind; params?: Record<string, number> }[] = [
  ...[20, 50, 100, 200].map((n) => ({ label: `SMA ${n}`, kind: "sma" as const, params: { period: n } })),
  ...[9, 12, 20, 26, 50, 200].map((n) => ({ label: `EMA ${n}`, kind: "ema" as const, params: { period: n } })),
  { label: "Bollinger Bands (20, 2)", kind: "bb" },
  { label: "VWAP", kind: "vwap" },
  { label: "Ichimoku Cloud", kind: "ichimoku" },
  { label: "Fibonacci retracement (auto)", kind: "fib" },
  { label: "RSI (14)", kind: "rsi" },
  { label: "MACD (12, 26, 9)", kind: "macd" },
  { label: "Stochastic (14, 3, 3)", kind: "stoch" },
  { label: "ATR (14)", kind: "atr" },
  { label: "ADX (14)", kind: "adx" },
  { label: "OBV", kind: "obv" },
];

export function IndicatorBar() {
  const t = useT();
  const indicators = useStore((s) => s.indicators);
  const setPrefs = useStore((s) => s.setPrefs);
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  const [edit, setEdit] = useState<{ id: string; rect: DOMRect } | null>(null);

  const update = (id: string, patch: Partial<IndicatorConfig>) =>
    setPrefs({ indicators: indicators.map((i) => (i.id === id ? { ...i, ...patch } : i)) });

  const addPreset = (pr: (typeof PRESETS)[number]) => {
    const params: Record<string, number> = {};
    for (const p of PARAMS[pr.kind]) params[p.key] = p.def;
    Object.assign(params, pr.params ?? {});
    const used = new Set(indicators.map((i) => i.color));
    const color = PALETTE.find((c) => !used.has(c)) ?? PALETTE[indicators.length % PALETTE.length];
    const id = `${pr.kind}${Date.now().toString(36)}`;
    setPrefs({ indicators: [...indicators, { id, kind: pr.kind, params, color, width: 2, visible: true }] });
  };

  const items: MenuItem[] = PRESETS.map((p) => ({ label: p.label, onClick: () => addPreset(p) }));
  const editing = indicators.find((i) => i.id === edit?.id);

  return (
    <div className="ind-list">
      {indicators.map((cfg) => (
        <span key={cfg.id} className={"ind-chip" + (cfg.visible ? "" : " off")}>
          <span className="sw" style={{ background: cfg.color }} />
          <span
            style={{ cursor: "pointer" }}
            onClick={(e) => setEdit({ id: cfg.id, rect: (e.currentTarget as HTMLElement).getBoundingClientRect() })}
            title={t("indicators")}
          >
            {cfg.kind === "fib" ? t("fibAuto") : indicatorLabel(cfg)}
          </span>
          <button title={t("visible")} onClick={() => update(cfg.id, { visible: !cfg.visible })}>
            <IEye />
          </button>
          <button title={t("delete")} onClick={() => setPrefs({ indicators: indicators.filter((i) => i.id !== cfg.id) })}>
            <IX />
          </button>
        </span>
      ))}
      <button
        className="toggle"
        onClick={(e) => {
          const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
          setMenu({ x: r.left, y: r.bottom + 4 });
        }}
        style={{ display: "inline-flex", alignItems: "center", gap: 4 }}
      >
        <IPlus width={14} height={14} /> {t("addIndicator")}
      </button>
      {menu && <Menu x={menu.x} y={menu.y} items={items} onClose={() => setMenu(null)} />}
      {editing && edit && (
        <Popover anchor={edit.rect} onClose={() => setEdit(null)} width={260}>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>{editing.kind === "fib" ? t("fibAuto") : indicatorLabel(editing)}</div>
          {PARAMS[editing.kind].map((p) => (
            <div className="field" key={p.key}>
              <label>{p.label === "period" ? t("period") : p.label === "fast" ? t("fast") : p.label === "slow" ? t("slow") : p.label}</label>
              <input
                type="number"
                min={p.step ? 0.1 : 1}
                max={p.step ? 10 : 500}
                step={p.step ?? 1}
                value={editing.params[p.key] ?? p.def}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (!isFinite(v) || v <= 0) return;
                  update(editing.id, { params: { ...editing.params, [p.key]: v } });
                }}
              />
            </div>
          ))}
          <div className="field">
            <label>{t("color")}</label>
            <input type="color" value={editing.color} onChange={(e) => update(editing.id, { color: e.target.value })} />
          </div>
          <div className="field">
            <label>{t("lineWidth")}</label>
            <select value={editing.width} onChange={(e) => update(editing.id, { width: Number(e.target.value) })}>
              {[1, 2, 3, 4].map((w) => (
                <option key={w} value={w}>{w}px</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>{t("visible")}</label>
            <input type="checkbox" checked={editing.visible} onChange={(e) => update(editing.id, { visible: e.target.checked })} />
          </div>
        </Popover>
      )}
    </div>
  );
}
