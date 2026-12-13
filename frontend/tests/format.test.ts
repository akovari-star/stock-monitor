import { describe, expect, it } from "vitest";
import { fmtChange, fmtCompact, fmtPct, fmtPrice, fmtPriceCur, priceDigits } from "../src/format";

describe("priceDigits", () => {
  it("uses 2 decimals for normal prices and more for small ones", () => {
    expect(priceDigits(367.49)).toBe(2);
    expect(priceDigits(0.5)).toBe(4);
    expect(priceDigits(0.001)).toBe(6);
  });
  it("honours the source hint only for small prices", () => {
    expect(priceDigits(1.0523, 4)).toBe(4);
    expect(priceDigits(340.92, 4)).toBe(2);
  });
});

describe("number formatting", () => {
  it("formats prices per language", () => {
    expect(fmtPrice(1661, "en")).toBe("1,661.00");
    expect(fmtPrice(127.53, "hu")).toBe("127,53");
    expect(fmtPrice(null, "hu")).toBe("–");
  });
  it("signs percentages and changes", () => {
    expect(fmtPct(1.5612, "en")).toBe("+1.56%");
    expect(fmtPct(-0.32, "hu")).toMatch(/^[-−]0,32%$/);
    expect(fmtChange(-2.5, "en")).toMatch(/^[-−]2\.50$/);
  });
  it("shows HUF as Ft in Hungarian", () => {
    expect(fmtPriceCur(367.49, "HUF", "hu")).toContain("Ft");
    expect(fmtPriceCur(367.49, "HUF", "en")).toContain("HUF");
  });
  it("compacts large numbers", () => {
    expect(fmtCompact(1_500_000, "en")).toMatch(/1\.5\s?M/);
  });
});

describe("fmtChange reference price", () => {
  it("uses the price level for decimals", () => {
    expect(fmtChange(0.9988, "en", 2, 122.37)).toBe("+1.00");
    expect(fmtChange(0.0012, "en", 4, 1.0523)).toBe("+0.0012");
  });
});
