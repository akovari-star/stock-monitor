// Mapping between "display time" (see backend timeutil) and the chart's logical bar index.
// Drawings are stored as (time, price) so they survive interval changes; the logical
// position is interpolated between bars and extrapolated past both ends of the data.

export class TimeAxis {
  times: number[] = [];
  step = 86400;

  setTimes(times: number[]) {
    this.times = times;
    const n = times.length;
    if (n >= 2) {
      const diffs: number[] = [];
      for (let i = Math.max(1, n - 40); i < n; i++) diffs.push(times[i] - times[i - 1]);
      diffs.sort((a, b) => a - b);
      this.step = diffs[Math.floor(diffs.length / 2)] || 86400;
    }
  }

  /** Display time -> fractional logical index. */
  logicalOf(t: number): number {
    const a = this.times;
    const n = a.length;
    if (!n) return 0;
    if (t <= a[0]) return (t - a[0]) / this.step;
    if (t >= a[n - 1]) return n - 1 + (t - a[n - 1]) / this.step;
    let lo = 0;
    let hi = n - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (a[mid] <= t) lo = mid;
      else hi = mid;
    }
    const span = a[hi] - a[lo];
    return lo + (span > 0 ? (t - a[lo]) / span : 0);
  }

  /** Fractional logical index -> display time. */
  timeOf(l: number): number {
    const a = this.times;
    const n = a.length;
    if (!n) return 0;
    if (l <= 0) return Math.round(a[0] + l * this.step);
    if (l >= n - 1) return Math.round(a[n - 1] + (l - (n - 1)) * this.step);
    const i = Math.floor(l);
    const f = l - i;
    return Math.round(a[i] + f * (a[i + 1] - a[i]));
  }
}

export function distToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - x1) * dx + (py - y1) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  const x = x1 + t * dx;
  const y = y1 + t * dy;
  return Math.hypot(px - x, py - y);
}
