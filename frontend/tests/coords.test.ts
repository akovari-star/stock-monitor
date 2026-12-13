import { describe, expect, it } from "vitest";
import { TimeAxis, distToSegment } from "../src/chart/coords";

describe("TimeAxis", () => {
  const ax = new TimeAxis();
  // Mon..Fri, then a weekend gap
  const d = 86400;
  ax.setTimes([0, d, 2 * d, 3 * d, 4 * d, 7 * d, 8 * d]);

  it("maps bar times to integer indices and back", () => {
    expect(ax.logicalOf(0)).toBe(0);
    expect(ax.logicalOf(7 * d)).toBe(5);
    expect(ax.timeOf(5)).toBe(7 * d);
  });
  it("interpolates across gaps and extrapolates past the ends", () => {
    expect(ax.logicalOf(5.5 * d)).toBeCloseTo(4.5);
    expect(ax.logicalOf(10 * d)).toBeCloseTo(8);
    expect(ax.timeOf(-2)).toBe(-2 * d);
  });
  it("round-trips arbitrary positions", () => {
    for (const l of [-3.2, 0.25, 4.75, 6, 9.5]) expect(ax.logicalOf(ax.timeOf(l))).toBeCloseTo(l, 4);
  });
});

describe("distToSegment", () => {
  it("measures perpendicular and endpoint distance", () => {
    expect(distToSegment(5, 3, 0, 0, 10, 0)).toBeCloseTo(3);
    expect(distToSegment(13, 4, 0, 0, 10, 0)).toBeCloseTo(5);
  });
});
