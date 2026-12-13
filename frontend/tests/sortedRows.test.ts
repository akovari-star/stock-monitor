import { describe, expect, it } from "vitest";
import { sortedRows } from "../src/components/Sidebar";

const wl: any = {
  id: 1, name: "t", sort_mode: "custom",
  items: [
    { symbol: "A", group: "" }, { symbol: "B", group: "Tech" }, { symbol: "C", group: "" }, { symbol: "D", group: "Tech" },
  ],
};
const quotes: any = { A: { change_pct: 1, short_name: "Zed" }, B: { change_pct: 3, short_name: "Alpha" },
  C: { change_pct: -2, short_name: "Mid" }, D: { change_pct: 0, short_name: "Beta" } };

describe("sortedRows", () => {
  it("keeps custom order with ungrouped first, then groups", () => {
    const r = sortedRows(wl, quotes, []);
    expect(r.map((x: any) => x.kind === "head" ? `#${x.group}` : x.symbol)).toEqual(["A", "C", "#Tech", "B", "D"]);
  });
  it("hides collapsed group members", () => {
    expect(sortedRows(wl, quotes, ["Tech"]).length).toBe(3);
  });
  it("sorts by change and by name", () => {
    expect(sortedRows({ ...wl, sort_mode: "change" }, quotes, []).map((x: any) => x.symbol)).toEqual(["B", "A", "D", "C"]);
    expect(sortedRows({ ...wl, sort_mode: "name" }, quotes, []).map((x: any) => x.symbol)).toEqual(["B", "D", "C", "A"]);
  });
});
