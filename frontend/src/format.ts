import type { Lang } from "./i18n";

const cache = new Map<string, Intl.NumberFormat>();
function nf(lang: Lang, min: number, max: number, extra: Intl.NumberFormatOptions = {}) {
  const key = `${lang}|${min}|${max}|${JSON.stringify(extra)}`;
  let f = cache.get(key);
  if (!f) {
    f = new Intl.NumberFormat(lang === "hu" ? "hu-HU" : "en-US", {
      minimumFractionDigits: min,
      maximumFractionDigits: max,
      ...extra,
    });
    cache.set(key, f);
  }
  return f;
}

/** Decimal places appropriate for a price level (or the source's price hint). */
export function priceDigits(v: number, hint?: number | null): number {
  const a = Math.abs(v);
  let d = a >= 1 ? 2 : a >= 0.01 ? 4 : 6;
  // the source's hint (e.g. 4 for FX) only matters for small prices like EUR/USD 1.0523
  if (hint != null && a < 10 && hint > d) d = Math.min(hint, 6);
  return d;
}

export function fmtNum(v: number | null | undefined, lang: Lang, digits = 2): string {
  if (v == null || !isFinite(v)) return "–";
  return nf(lang, digits, digits).format(v);
}

export function fmtPrice(v: number | null | undefined, lang: Lang, hint?: number | null): string {
  if (v == null || !isFinite(v)) return "–";
  const d = priceDigits(v, hint);
  return nf(lang, d, d).format(v);
}

export function currencyLabel(cur: string | null | undefined, lang: Lang): string {
  if (!cur) return "";
  if (cur === "HUF") return lang === "hu" ? "Ft" : "HUF";
  return cur;
}

/** "367,49 Ft" style (Apple Stocks shows the currency after the price; indices have none). */
export function fmtPriceCur(v: number | null | undefined, cur: string | null | undefined, lang: Lang, type?: string | null, hint?: number | null) {
  const p = fmtPrice(v, lang, hint);
  if (type === "index" || !cur || p === "–") return p;
  // FX pairs quoted in the counter currency (EURHUF=X -> Ft) like the reference screenshot
  return `${p} ${currencyLabel(cur, lang)}`;
}

export function fmtPct(v: number | null | undefined, lang: Lang, digits = 2): string {
  if (v == null || !isFinite(v)) return "–";
  const s = nf(lang, digits, digits).format(Math.abs(v));
  return `${v > 0 ? "+" : v < 0 ? "-" : ""}${s}%`;
}

/** Signed absolute change; decimals follow the price level (`ref`) so 122.37 → "+0.99", not "+0.9988". */
export function fmtChange(v: number | null | undefined, lang: Lang, hint?: number | null, ref?: number | null): string {
  if (v == null || !isFinite(v)) return "–";
  const d = priceDigits(ref != null && isFinite(ref) && ref !== 0 ? ref : v === 0 ? 1 : Math.abs(v) < 1 ? 0.5 : v, hint);
  return `${v > 0 ? "+" : v < 0 ? "-" : ""}${nf(lang, d, d).format(Math.abs(v))}`;
}

export function fmtCompact(v: number | null | undefined, lang: Lang): string {
  if (v == null || !isFinite(v)) return "–";
  const a = Math.abs(v);
  const units = lang === "hu" ? ["", "E", "M", "Mrd", "B"] : ["", "K", "M", "B", "T"];
  let i = 0;
  let x = a;
  while (x >= 1000 && i < units.length - 1) {
    x /= 1000;
    i++;
  }
  return `${v < 0 ? "-" : ""}${nf(lang, 0, x < 10 && i > 0 ? 2 : x < 100 && i > 0 ? 1 : 0).format(x)}${units[i] ? " " + units[i] : ""}`;
}

const dtCache = new Map<string, Intl.DateTimeFormat>();
function dtf(lang: Lang, opts: Intl.DateTimeFormatOptions) {
  const key = lang + JSON.stringify(opts);
  let f = dtCache.get(key);
  if (!f) {
    f = new Intl.DateTimeFormat(lang === "hu" ? "hu-HU" : "en-US", opts);
    dtCache.set(key, f);
  }
  return f;
}

/** Real point in time (unix seconds) in the browser's time zone. */
export function fmtDateTime(ts: number | null | undefined, lang: Lang, withYear = false): string {
  if (!ts) return "–";
  return dtf(lang, { year: withYear ? "numeric" : undefined, month: "long", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(ts * 1000));
}

export function fmtTime(ts: number, lang: Lang): string {
  return dtf(lang, { hour: "2-digit", minute: "2-digit" }).format(new Date(ts * 1000));
}

/** Chart "display time" (exchange wall clock encoded as UTC). */
export function fmtDisplayTime(t: number, lang: Lang, intraday: boolean): string {
  const opts: Intl.DateTimeFormatOptions = intraday
    ? { timeZone: "UTC", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
    : { timeZone: "UTC", year: "numeric", month: "short", day: "numeric" };
  return dtf(lang, opts).format(new Date(t * 1000));
}

export function todayTitle(lang: Lang): string {
  return dtf(lang, { month: "long", day: "numeric" }).format(new Date()) + (lang === "hu" ? "." : "");
}

export function relTime(ts: number, lang: Lang): string {
  const d = Math.max(0, Date.now() / 1000 - ts);
  const rtf = new Intl.RelativeTimeFormat(lang === "hu" ? "hu" : "en", { numeric: "auto" });
  if (d < 3600) return rtf.format(-Math.round(d / 60), "minute");
  if (d < 86400) return rtf.format(-Math.round(d / 3600), "hour");
  if (d < 86400 * 7) return rtf.format(-Math.round(d / 86400), "day");
  return rtf.format(-Math.round(d / 86400 / 7), "week");
}
