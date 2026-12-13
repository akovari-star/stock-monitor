import { useEffect, useState } from "react";
import { api } from "../api";
import { fmtDateTime } from "../format";
import { useT, type TKey } from "../i18n";
import { useStore } from "../store";
import type { Alert, AlertEvent } from "../types";
import { ITrash, IX } from "./icons";

const KINDS = ["price_above", "price_below", "change_pct", "rsi", "ma_cross", "macd_cross", "new_52w", "drawdown"] as const;
type Kind = (typeof KINDS)[number];

function defaults(kind: Kind, price: number | null): Record<string, any> {
  switch (kind) {
    case "price_above": return { value: price ? +(price * 1.05).toPrecision(5) : 0 };
    case "price_below": return { value: price ? +(price * 0.95).toPrecision(5) : 0 };
    case "change_pct": return { threshold: 3, direction: "any" };
    case "rsi": return { low: 0, high: 30, period: 14 };
    case "ma_cross": return { fast: "price", slow: 50, type: "sma", direction: "any" };
    case "macd_cross": return { direction: "any", fast: 12, slow: 26, signal: 9 };
    case "new_52w": return { which: "any" };
    case "drawdown": return { pct: 10, reference: "52w" };
  }
}

export function describeAlert(a: Alert, t: (k: TKey) => string): string {
  const p = a.params;
  const k = t(`ak_${a.kind}` as TKey);
  switch (a.kind) {
    case "price_above":
    case "price_below": return `${k}: ${p.value}`;
    case "change_pct": return `${k}: ±${p.threshold}% (${t(`dir_${p.direction}` as TKey)})`;
    case "rsi": return `${k}: RSI${p.period} ${p.low}–${p.high}`;
    case "ma_cross": return `${k}: ${p.fast === "price" ? t("price") : `${p.type.toUpperCase()}${p.fast}`} × ${p.type.toUpperCase()}${p.slow} (${t(`dir_${p.direction}` as TKey)})`;
    case "macd_cross": return `${k} (${t(`dir_${p.direction}` as TKey)})`;
    case "new_52w": return `${k}: ${t(`which_${p.which}` as TKey)}`;
    case "drawdown": return `${k}: −${p.pct}% (${t(`ref_${p.reference}` as TKey)})`;
  }
  return k;
}

export function AlertsDrawer() {
  const t = useT();
  const lang = useStore((s) => s.lang);
  const selected = useStore((s) => s.selected);
  const quote = useStore((s) => (s.selected ? s.quotes[s.selected] : undefined));
  const smtp = useStore((s) => s.config?.smtp_configured ?? false);
  const desktop = useStore((s) => s.config?.desktop ?? false);
  const toast = useStore((s) => s.toast);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [events, setEvents] = useState<AlertEvent[]>([]);
  const [form, setForm] = useState<null | { symbol: string; kind: Kind; params: Record<string, any>; note: string; notify_app: boolean; notify_browser: boolean; notify_email: boolean }>(null);
  const [perm, setPerm] = useState(typeof Notification !== "undefined" ? Notification.permission : "denied");

  const load = () => {
    api.get<Alert[]>("/api/alerts").then(setAlerts).catch(() => undefined);
    api.get<{ events: AlertEvent[]; unread: number }>("/api/alerts/events?limit=100").then((r) => {
      setEvents(r.events);
      useStore.setState({ unreadAlerts: r.unread });
    }).catch(() => undefined);
  };
  useEffect(load, []);

  const close = () => useStore.setState({ panel: null });
  const startNew = () =>
    setForm({
      symbol: selected ?? "",
      kind: "price_above",
      params: defaults("price_above", quote?.price ?? null),
      note: "",
      notify_app: true,
      notify_browser: true,
      notify_email: false,
    });

  const save = async () => {
    if (!form) return;
    try {
      await api.post("/api/alerts", { ...form, symbol: form.symbol.trim().toUpperCase() });
      setForm(null);
      load();
    } catch (e: any) {
      toast(e.message, "error");
    }
  };

  const setParam = (k: string, v: any) => form && setForm({ ...form, params: { ...form.params, [k]: v } });
  const num = (k: string, label: TKey, step = "any") => (
    <div className="field" key={k}>
      <label>{t(label)}</label>
      <input type="number" step={step} value={form?.params[k] ?? ""} onChange={(e) => setParam(k, e.target.value === "" ? "" : Number(e.target.value))} />
    </div>
  );
  const sel = (k: string, label: TKey, opts: [string, string][]) => (
    <div className="field" key={k}>
      <label>{t(label)}</label>
      <select value={form?.params[k]} onChange={(e) => setParam(k, e.target.value)}>
        {opts.map(([v, l]) => (
          <option key={v} value={v}>{l}</option>
        ))}
      </select>
    </div>
  );
  const dirs: [string, string][] = [["any", t("dir_any")], ["up", t("dir_up")], ["down", t("dir_down")]];

  return (
    <>
      <div className="drawer-backdrop" onClick={close} />
      <aside className="drawer" data-testid="alerts-drawer">
        <header>
          <h2>{t("alerts")}</h2>
          <button className="icon-btn" onClick={close} aria-label={t("close")}><IX /></button>
        </header>
        <div className="body">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <button className="btn primary" onClick={startNew}>+ {t("newAlert")}</button>
            {desktop && <span className="muted small">✓ {t("nativeNotifications")}</span>}
            {!desktop && perm !== "granted" && typeof Notification !== "undefined" && (
              <button
                className="btn"
                onClick={async () => setPerm(await Notification.requestPermission())}
                disabled={perm === "denied"}
              >
                {perm === "denied" ? t("notificationsBlocked") : t("enableNotifications")}
              </button>
            )}
            {!desktop && perm === "granted" && <span className="muted small">✓ {t("notificationsOn")}</span>}
          </div>

          {form && (
            <div className="card">
              <div className="field">
                <label>Ticker</label>
                <input type="text" value={form.symbol} onChange={(e) => setForm({ ...form, symbol: e.target.value })} />
              </div>
              <div className="field">
                <label>{t("alertKind")}</label>
                <select
                  value={form.kind}
                  onChange={(e) => {
                    const kind = e.target.value as Kind;
                    setForm({ ...form, kind, params: defaults(kind, quote?.price ?? null) });
                  }}
                >
                  {KINDS.map((k) => (
                    <option key={k} value={k}>{t(`ak_${k}` as TKey)}</option>
                  ))}
                </select>
              </div>
              {(form.kind === "price_above" || form.kind === "price_below") && num("value", "value")}
              {form.kind === "change_pct" && [num("threshold", "threshold"), sel("direction", "direction", dirs)]}
              {form.kind === "rsi" && [num("low", "low"), num("high", "high"), num("period", "period", "1")]}
              {form.kind === "ma_cross" && [
                sel("type", "maType", [["sma", "SMA"], ["ema", "EMA"]]),
                <div className="field" key="fast">
                  <label>{t("fast")}</label>
                  <input
                    type="text"
                    value={form.params.fast}
                    onChange={(e) => setParam("fast", e.target.value === "price" || e.target.value === "" ? "price" : Number(e.target.value) || e.target.value)}
                    placeholder="price / 20"
                  />
                </div>,
                num("slow", "slow", "1"),
                sel("direction", "direction", dirs),
              ]}
              {form.kind === "macd_cross" && sel("direction", "direction", dirs)}
              {form.kind === "new_52w" && sel("which", "which", [["any", t("which_any")], ["high", t("which_high")], ["low", t("which_low")]])}
              {form.kind === "drawdown" && [num("pct", "pct"), sel("reference", "reference", [["52w", t("ref_52w")], ["ath", t("ref_ath")]])]}
              <div className="field">
                <label>{t("note")}</label>
                <input type="text" value={form.note} maxLength={200} onChange={(e) => setForm({ ...form, note: e.target.value })} />
              </div>
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "8px 0" }}>
                <label className="check"><input type="checkbox" checked={form.notify_app} onChange={(e) => setForm({ ...form, notify_app: e.target.checked })} />{t("notifyApp")}</label>
                <label className="check"><input type="checkbox" checked={form.notify_browser} onChange={(e) => setForm({ ...form, notify_browser: e.target.checked })} />{t(desktop ? "notifyNative" : "notifyBrowser")}</label>
                <label className="check" title={smtp ? "" : t("smtpMissing")}>
                  <input type="checkbox" disabled={!smtp} checked={form.notify_email} onChange={(e) => setForm({ ...form, notify_email: e.target.checked })} />
                  {t("notifyEmail")}{!smtp && <span className="muted small"> ({t("smtpMissing")})</span>}
                </label>
              </div>
              <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                <button className="btn" onClick={() => setForm(null)}>{t("cancel")}</button>
                <button className="btn primary" onClick={save} disabled={!form.symbol.trim()}>{t("save")}</button>
              </div>
            </div>
          )}

          {!alerts.length && !form && <p className="muted">{t("noAlerts")}</p>}
          {alerts.map((a) => (
            <div className="card alert-row" key={a.id} style={{ opacity: a.enabled ? 1 : 0.55 }}>
              <div style={{ minWidth: 0 }}>
                <div className="ttl">{a.symbol}</div>
                <div className="sub">{describeAlert(a, t)}</div>
                {a.note && <div className="sub">{a.note}</div>}
                <div className="sub">
                  {a.last_triggered_at ? `${t("triggered")}: ${fmtDateTime(a.last_triggered_at, lang)} · ` : ""}
                  {a.armed ? t("armed") : t("waitingReset")}
                  {a.notify_email ? " · ✉" : ""}
                </div>
              </div>
              <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
                <label className="check" title={t("enabled")}>
                  <input
                    type="checkbox"
                    checked={a.enabled}
                    onChange={async (e) => {
                      await api.patch(`/api/alerts/${a.id}`, { enabled: e.target.checked });
                      load();
                    }}
                  />
                </label>
                <button
                  className="icon-btn"
                  aria-label={t("delete")}
                  onClick={async () => {
                    if (!confirm(t("confirmDeleteAlert"))) return;
                    await api.del(`/api/alerts/${a.id}`);
                    load();
                  }}
                >
                  <ITrash />
                </button>
              </div>
            </div>
          ))}

          <div className="section-title" style={{ fontSize: 17 }}>
            <span>{t("history")}</span>
            {events.some((e) => !e.read) && (
              <button
                className="toggle"
                onClick={async () => {
                  await api.post("/api/alerts/events/read", { all: true });
                  load();
                }}
              >
                {t("markAllRead")}
              </button>
            )}
          </div>
          {!events.length && <p className="muted">{t("noEvents")}</p>}
          {events.map((e) => (
            <div key={e.id} className={"event" + (e.read ? "" : " unread")}>
              <div>{e.message}</div>
              <div className="when">{fmtDateTime(e.triggered_at, lang, true)}</div>
            </div>
          ))}
        </div>
      </aside>
    </>
  );
}
