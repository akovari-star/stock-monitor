// Drawing tools rendered as a lightweight-charts series primitive (so they stay in sync with
// zoom/scroll/price-scale changes) plus hit testing used by the interaction controller.
import type {
  IChartApi, IPrimitivePaneRenderer, IPrimitivePaneView, ISeriesApi, ISeriesPrimitive, Logical,
  SeriesAttachedParameter, SeriesType, Time,
} from "lightweight-charts";
import type { CanvasRenderingTarget2D } from "fancy-canvas";
import type { Drawing, DrawingType, Point } from "../types";
import { TimeAxis, distToSegment } from "./coords";

export const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
export const POINTS_NEEDED: Record<DrawingType, number> = {
  hline: 1, vline: 1, text: 1, trend: 2, zone: 2, fib: 2, rect: 2, measure: 2, channel: 3,
};

export interface Hit {
  id: string;
  part: "body" | number; // number = anchor index
}

function alpha(color: string, a: number): string {
  if (color.startsWith("#") && color.length === 7) {
    const r = parseInt(color.slice(1, 3), 16);
    const g = parseInt(color.slice(3, 5), 16);
    const b = parseInt(color.slice(5, 7), 16);
    return `rgba(${r},${g},${b},${a})`;
  }
  return color;
}

export class DrawingsPrimitive implements ISeriesPrimitive<Time> {
  chart: IChartApi | null = null;
  series: ISeriesApi<SeriesType> | null = null;
  requestUpdate: (() => void) | null = null;
  axis = new TimeAxis();
  drawings: Drawing[] = [];
  selectedId: string | null = null;
  preview: Drawing | null = null;
  fmtPrice: (p: number) => string = (p) => p.toFixed(2);
  fmtPct: (p: number) => string = (p) => `${p.toFixed(2)}%`;
  private views: IPrimitivePaneView[];

  constructor() {
    const self = this;
    const renderer: IPrimitivePaneRenderer = {
      draw(target: CanvasRenderingTarget2D) {
        target.useMediaCoordinateSpace(({ context, mediaSize }) => self.render(context, mediaSize.width, mediaSize.height));
      },
    };
    this.views = [{ renderer: () => renderer, zOrder: () => "top" }];
  }

  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart as IChartApi;
    this.series = p.series as ISeriesApi<SeriesType>;
    this.requestUpdate = p.requestUpdate;
  }
  detached() {
    this.chart = null;
    this.series = null;
    this.requestUpdate = null;
  }
  paneViews() {
    return this.views;
  }
  update() {
    this.requestUpdate?.();
  }

  // ---------------------------------------------------------------- coordinates
  xOf(t: number): number | null {
    if (!this.chart) return null;
    const c = this.chart.timeScale().logicalToCoordinate(this.axis.logicalOf(t) as Logical);
    return c == null ? null : (c as number);
  }
  yOf(p: number): number | null {
    if (!this.series) return null;
    const c = this.series.priceToCoordinate(p);
    return c == null ? null : (c as number);
  }
  pointAt(x: number, y: number): Point | null {
    if (!this.chart || !this.series) return null;
    const l = this.chart.timeScale().coordinateToLogical(x);
    const p = this.series.coordinateToPrice(y);
    if (l == null || p == null) return null;
    return { t: this.axis.timeOf(l as number), p: p as number };
  }

  private xy(pt: Point): [number, number] | null {
    const x = this.xOf(pt.t);
    const y = this.yOf(pt.p);
    if (x == null || y == null) return null;
    return [x, y];
  }

  // ---------------------------------------------------------------- hit test
  hit(x: number, y: number): Hit | null {
    const tol = 6;
    const list = [...this.drawings].reverse();
    // anchors of the selected drawing first
    const sel = this.drawings.find((d) => d.id === this.selectedId);
    if (sel) {
      for (let i = 0; i < sel.points.length; i++) {
        const q = this.anchorXY(sel, i);
        if (q && Math.hypot(q[0] - x, q[1] - y) <= tol + 2) return { id: sel.id, part: i };
      }
    }
    for (const d of list) if (this.hitBody(d, x, y, tol)) return { id: d.id, part: "body" };
    return null;
  }

  private anchorXY(d: Drawing, i: number): [number, number] | null {
    const pt = d.points[i];
    if (!pt) return null;
    if (d.type === "hline") {
      const y = this.yOf(pt.p);
      const x = this.xOf(pt.t);
      return y == null ? null : [x ?? 40, y];
    }
    if (d.type === "vline") {
      const x = this.xOf(pt.t);
      const y = this.yOf(pt.p);
      return x == null ? null : [x, y ?? 40];
    }
    return this.xy(pt);
  }

  private hitBody(d: Drawing, x: number, y: number, tol: number): boolean {
    const P = d.points.map((p) => this.xy(p));
    switch (d.type) {
      case "hline": {
        const yy = this.yOf(d.points[0].p);
        return yy != null && Math.abs(yy - y) <= tol;
      }
      case "vline": {
        const xx = this.xOf(d.points[0].t);
        return xx != null && Math.abs(xx - x) <= tol;
      }
      case "trend":
        return !!(P[0] && P[1]) && distToSegment(x, y, P[0]![0], P[0]![1], P[1]![0], P[1]![1]) <= tol;
      case "channel": {
        if (!P[0] || !P[1]) return false;
        if (distToSegment(x, y, P[0][0], P[0][1], P[1][0], P[1][1]) <= tol) return true;
        const off = this.channelOffset(d);
        if (off == null) return false;
        const a = this.xy({ t: d.points[0].t, p: d.points[0].p + off });
        const b = this.xy({ t: d.points[1].t, p: d.points[1].p + off });
        return !!(a && b) && distToSegment(x, y, a[0], a[1], b[0], b[1]) <= tol;
      }
      case "zone": {
        const y1 = this.yOf(d.points[0].p);
        const y2 = this.yOf(d.points[1].p);
        return y1 != null && y2 != null && y >= Math.min(y1, y2) - tol && y <= Math.max(y1, y2) + tol;
      }
      case "rect":
      case "measure": {
        if (!P[0] || !P[1]) return false;
        const [x1, x2] = [Math.min(P[0][0], P[1][0]), Math.max(P[0][0], P[1][0])];
        const [y1, y2] = [Math.min(P[0][1], P[1][1]), Math.max(P[0][1], P[1][1])];
        return x >= x1 - tol && x <= x2 + tol && y >= y1 - tol && y <= y2 + tol;
      }
      case "fib": {
        if (!P[0] || !P[1]) return false;
        const xmin = Math.min(P[0][0], P[1][0]);
        if (x < xmin - tol) return false;
        for (const r of FIB_LEVELS) {
          const yy = this.yOf(this.fibPrice(d, r));
          if (yy != null && Math.abs(yy - y) <= tol) return true;
        }
        return false;
      }
      case "text": {
        if (!P[0]) return false;
        const w = Math.max(30, (d.text?.length ?? 4) * 7.5 + 12);
        return x >= P[0][0] - 2 && x <= P[0][0] + w && y >= P[0][1] - 20 && y <= P[0][1] + 4;
      }
    }
    return false;
  }

  channelOffset(d: Drawing): number | null {
    const [a, b, c] = d.points;
    if (!a || !b || !c) return null;
    const la = this.axis.logicalOf(a.t);
    const lb = this.axis.logicalOf(b.t);
    const lc = this.axis.logicalOf(c.t);
    const slope = lb !== la ? (b.p - a.p) / (lb - la) : 0;
    return c.p - (a.p + slope * (lc - la));
  }

  fibPrice(d: Drawing, r: number): number {
    const [a, b] = d.points;
    return b.p - (b.p - a.p) * r;
  }

  // ---------------------------------------------------------------- render
  private render(ctx: CanvasRenderingContext2D, w: number, h: number) {
    const all = this.preview ? [...this.drawings, this.preview] : this.drawings;
    for (const d of all) {
      ctx.save();
      try {
        this.renderOne(ctx, d, w, h, d.id === this.selectedId || d === this.preview);
      } finally {
        ctx.restore();
      }
    }
  }

  private label(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, color: string, align: CanvasTextAlign = "left") {
    ctx.font = "600 11px -apple-system, BlinkMacSystemFont, system-ui, sans-serif";
    const tw = ctx.measureText(text).width;
    const bx = align === "right" ? x - tw - 8 : align === "center" ? x - tw / 2 - 4 : x;
    ctx.fillStyle = "rgba(28,28,30,0.85)";
    ctx.fillRect(bx, y - 9, tw + 8, 17);
    ctx.fillStyle = color;
    ctx.textBaseline = "middle";
    ctx.fillText(text, bx + 4, y);
  }

  private renderOne(ctx: CanvasRenderingContext2D, d: Drawing, w: number, h: number, selected: boolean) {
    const color = d.color || "#0a84ff";
    ctx.strokeStyle = color;
    ctx.lineWidth = d.width || 1.5;
    ctx.fillStyle = alpha(color, 0.12);
    const P = d.points.map((p) => this.xy(p));
    const line = (x1: number, y1: number, x2: number, y2: number) => {
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    };
    switch (d.type) {
      case "hline": {
        const y = this.yOf(d.points[0].p);
        if (y == null) break;
        line(0, y, w, y);
        this.label(ctx, this.fmtPrice(d.points[0].p), w - 4, y, color, "right");
        break;
      }
      case "vline": {
        const x = this.xOf(d.points[0].t);
        if (x == null) break;
        line(x, 0, x, h);
        break;
      }
      case "trend": {
        if (P[0] && P[1]) line(P[0][0], P[0][1], P[1][0], P[1][1]);
        else if (P[0]) line(P[0][0], P[0][1], P[0][0], P[0][1]);
        break;
      }
      case "channel": {
        if (!P[0] || !P[1]) break;
        line(P[0][0], P[0][1], P[1][0], P[1][1]);
        const off = this.channelOffset(d);
        if (off != null) {
          const a = this.xy({ t: d.points[0].t, p: d.points[0].p + off });
          const b = this.xy({ t: d.points[1].t, p: d.points[1].p + off });
          if (a && b) {
            line(a[0], a[1], b[0], b[1]);
            ctx.beginPath();
            ctx.moveTo(P[0][0], P[0][1]);
            ctx.lineTo(P[1][0], P[1][1]);
            ctx.lineTo(b[0], b[1]);
            ctx.lineTo(a[0], a[1]);
            ctx.closePath();
            ctx.fill();
            ctx.setLineDash([4, 4]);
            ctx.globalAlpha = 0.6;
            line((P[0][0] + a[0]) / 2, (P[0][1] + a[1]) / 2, (P[1][0] + b[0]) / 2, (P[1][1] + b[1]) / 2);
            ctx.setLineDash([]);
            ctx.globalAlpha = 1;
          }
        }
        break;
      }
      case "zone": {
        if (d.points.length < 2) {
          const y = this.yOf(d.points[0].p);
          if (y != null) line(0, y, w, y);
          break;
        }
        const y1 = this.yOf(d.points[0].p);
        const y2 = this.yOf(d.points[1].p);
        if (y1 == null || y2 == null) break;
        ctx.fillStyle = alpha(color, 0.16);
        ctx.fillRect(0, Math.min(y1, y2), w, Math.abs(y2 - y1));
        ctx.globalAlpha = 0.7;
        line(0, y1, w, y1);
        line(0, y2, w, y2);
        ctx.globalAlpha = 1;
        const hi = Math.max(d.points[0].p, d.points[1].p);
        const lo = Math.min(d.points[0].p, d.points[1].p);
        this.label(ctx, `${this.fmtPrice(lo)} – ${this.fmtPrice(hi)}`, w - 4, Math.min(y1, y2) + 10, color, "right");
        break;
      }
      case "fib": {
        if (!P[0] || !P[1]) break;
        const x0 = Math.min(P[0][0], P[1][0]);
        ctx.setLineDash([]);
        ctx.globalAlpha = 0.5;
        line(P[0][0], P[0][1], P[1][0], P[1][1]);
        ctx.globalAlpha = 1;
        const colors = ["#8e8e93", "#ff453a", "#ff9f0a", "#30d158", "#0a84ff", "#5e5ce6", "#8e8e93"];
        FIB_LEVELS.forEach((r, i) => {
          const price = this.fibPrice(d, r);
          const y = this.yOf(price);
          if (y == null) return;
          ctx.strokeStyle = d.color && d.color !== "#0a84ff" ? d.color : colors[i];
          ctx.lineWidth = d.width || 1;
          line(x0, y, w, y);
          this.label(ctx, `${r.toFixed(3)}  ${this.fmtPrice(price)}`, x0 + 2, y - 9, ctx.strokeStyle as string);
        });
        break;
      }
      case "rect": {
        if (!P[0] || !P[1]) break;
        const x = Math.min(P[0][0], P[1][0]);
        const y = Math.min(P[0][1], P[1][1]);
        const rw = Math.abs(P[1][0] - P[0][0]);
        const rh = Math.abs(P[1][1] - P[0][1]);
        ctx.fillRect(x, y, rw, rh);
        ctx.strokeRect(x, y, rw, rh);
        break;
      }
      case "measure": {
        if (!P[0] || !P[1]) break;
        const [a, b] = d.points;
        const up = b.p >= a.p;
        const c = up ? "#30d158" : "#ff453a";
        ctx.fillStyle = alpha(c, 0.15);
        ctx.strokeStyle = c;
        const x = Math.min(P[0][0], P[1][0]);
        const y = Math.min(P[0][1], P[1][1]);
        ctx.fillRect(x, y, Math.abs(P[1][0] - P[0][0]), Math.abs(P[1][1] - P[0][1]));
        line(P[0][0], P[0][1], P[1][0], P[1][1]);
        const bars = Math.round(this.axis.logicalOf(b.t) - this.axis.logicalOf(a.t));
        const diff = b.p - a.p;
        const pct = a.p ? (diff / a.p) * 100 : 0;
        const txt = `${diff >= 0 ? "+" : ""}${this.fmtPrice(diff)} (${this.fmtPct(pct)}) · ${bars} bar`;
        this.label(ctx, txt, (P[0][0] + P[1][0]) / 2, (up ? y : y + Math.abs(P[1][1] - P[0][1])) + (up ? -12 : 12), c, "center");
        break;
      }
      case "text": {
        if (!P[0]) break;
        ctx.font = "600 13px -apple-system, BlinkMacSystemFont, system-ui, sans-serif";
        const txt = d.text || "…";
        const tw = ctx.measureText(txt).width;
        ctx.fillStyle = "rgba(28,28,30,0.85)";
        ctx.fillRect(P[0][0], P[0][1] - 18, tw + 12, 22);
        ctx.fillStyle = color;
        ctx.fillRect(P[0][0], P[0][1] - 18, 3, 22);
        ctx.fillStyle = "#f5f5f7";
        ctx.textBaseline = "middle";
        ctx.fillText(txt, P[0][0] + 8, P[0][1] - 7);
        break;
      }
    }
    if (selected) {
      ctx.fillStyle = "#1c1c1e";
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      for (let i = 0; i < d.points.length; i++) {
        const q = this.anchorXY(d, i);
        if (!q) continue;
        ctx.beginPath();
        ctx.arc(q[0], q[1], 4.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
    }
  }
}

/** Ichimoku cloud fill between span A and span B. */
export class CloudPrimitive implements ISeriesPrimitive<Time> {
  chart: IChartApi | null = null;
  series: ISeriesApi<SeriesType> | null = null;
  requestUpdate: (() => void) | null = null;
  a: { t: number; v: number }[] = [];
  b: Map<number, number> = new Map();
  axis: TimeAxis;
  private views: IPrimitivePaneView[];

  constructor(axis: TimeAxis) {
    this.axis = axis;
    const self = this;
    const renderer: IPrimitivePaneRenderer = {
      drawBackground(target: CanvasRenderingTarget2D) {
        target.useMediaCoordinateSpace(({ context }) => self.render(context));
      },
      draw() {},
    };
    this.views = [{ renderer: () => renderer, zOrder: () => "bottom" }];
  }
  attached(p: SeriesAttachedParameter<Time>) {
    this.chart = p.chart as IChartApi;
    this.series = p.series as ISeriesApi<SeriesType>;
    this.requestUpdate = p.requestUpdate;
  }
  detached() {
    this.chart = null;
  }
  paneViews() {
    return this.views;
  }
  setData(a: { t: number; v: number }[], b: { t: number; v: number }[]) {
    this.a = a;
    this.b = new Map(b.map((x) => [x.t, x.v]));
    this.requestUpdate?.();
  }
  private render(ctx: CanvasRenderingContext2D) {
    if (!this.chart || !this.series || this.a.length < 2) return;
    const ts = this.chart.timeScale();
    let prev: [number, number, number] | null = null;
    for (const pa of this.a) {
      const vb = this.b.get(pa.t);
      if (vb == null) continue;
      const x = ts.logicalToCoordinate(this.axis.logicalOf(pa.t) as Logical);
      const ya = this.series.priceToCoordinate(pa.v);
      const yb = this.series.priceToCoordinate(vb);
      if (x == null || ya == null || yb == null) continue;
      if (prev) {
        ctx.fillStyle = pa.v >= vb ? "rgba(48,209,88,0.13)" : "rgba(255,69,58,0.13)";
        ctx.beginPath();
        ctx.moveTo(prev[0], prev[1]);
        ctx.lineTo(x, ya);
        ctx.lineTo(x, yb);
        ctx.lineTo(prev[0], prev[2]);
        ctx.closePath();
        ctx.fill();
      }
      prev = [x as number, ya as number, yb as number];
    }
  }
}
