import { expect, test, type Page } from "@playwright/test";

const PASSWORD = "e2e-password";

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel(/Jelszó|Password/).fill(PASSWORD);
  await page.keyboard.press("Enter");
  await expect(page.locator('[role="option"][data-symbol]').first()).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test("rejects a wrong password", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel(/Jelszó|Password/).fill("nope");
  await page.keyboard.press("Enter");
  await expect(page.locator(".login")).toContainText(/hibás|Wrong|Invalid|Érvénytelen/i);
});

test("watchlist, instrument header and ranges", async ({ page }) => {
  await login(page);
  const rows = page.locator('[role="option"][data-symbol]');
  await expect(rows).toHaveCount(6);
  await expect(rows.filter({ hasText: "Alpha Corp" })).toBeVisible();
  await rows.filter({ hasText: "Alpha Corp" }).click();
  await expect(page.getByTestId("inst-symbol")).toHaveText("AAA");
  await expect(page.locator(".inst-head")).toContainText("USD");
  for (const r of ["1D", "1W", "3M", "5Y", "ALL", "1Y"]) {
    await page.getByRole("tab", { name: r, exact: true }).click();
    await expect(page.getByRole("tab", { name: r, exact: true })).toHaveAttribute("aria-selected", "true");
  }
  await expect(page.locator(".tv-lightweight-charts, canvas").first()).toBeVisible();
  // keyboard navigation moves the selection
  await page.locator("body").press("ArrowDown");
  await expect(page.getByTestId("inst-symbol")).not.toHaveText("AAA");
});

test("search and add, then remove", async ({ page }) => {
  await login(page);
  await page.getByRole("option", { name: /Gamma/ }).first().click({ button: "right" });
  await page.getByRole("menuitem", { name: /Eltávolítás|Remove/ }).click();
  await expect(page.locator('[role="option"][data-symbol="CCC.SW"]')).toHaveCount(0);
  await page.getByLabel(/Keresés|Search/).fill("gamma");
  await page.locator(".results .result").filter({ hasText: "CCC.SW" }).getByRole("button").click();
  await expect(page.locator(".results .result").filter({ hasText: "CCC.SW" }).getByRole("button")).toHaveText("✓");
  await page.getByRole("button", { name: "clear" }).click();
  await expect(page.locator('[role="option"][data-symbol="CCC.SW"]')).toHaveCount(1);
});

test("technical analysis mode with indicators, drawing and summary", async ({ page }) => {
  await login(page);
  await page.locator('[role="option"][data-symbol="AAA"]').click();
  await page.getByRole("button", { name: "Technical analysis" }).click();
  await expect(page.getByRole("toolbar", { name: /Rajzeszközök|Drawing/ })).toBeVisible();
  await expect(page.getByTestId("analysis")).toContainText(/negative|positive|neutral/i);
  // draw a horizontal line and check it was persisted
  await page.getByRole("button", { name: "Horizontal line" }).click();
  const chart = page.getByTestId("chart");
  const box = (await chart.boundingBox())!;
  await page.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.3);
  await expect.poll(async () => {
    const r = await page.request.get("/api/drawings/AAA");
    return (await r.json()).length;
  }).toBeGreaterThan(0);
});

test("scrolling left loads older history", async ({ page }) => {
  await login(page);
  await page.locator('[role="option"][data-symbol="AAA"]').click();
  await page.getByRole("tab", { name: "3M", exact: true }).click();
  await page.getByRole("button", { name: "Technical analysis" }).click();
  const chart = page.getByTestId("chart");
  const box = (await chart.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 3);
  const older = page.waitForRequest((r) => r.url().includes("/api/history/AAA") && r.url().includes("from_t="));
  for (let i = 0; i < 8; i++) await page.mouse.wheel(-400, 0);
  const req = await older;
  const res = await (await req.response())!.json();
  expect(res.bars.length).toBeGreaterThan(80);
  expect(res.visible_from).toBeLessThan(Date.now() / 1000 - 150 * 86400);
});

test("compare view", async ({ page }) => {
  await login(page);
  await page.getByRole("button", { name: /Összehasonlítás|Compare/ }).first().click();
  await expect(page.getByRole("heading", { name: /Összehasonlítás|Compare/ })).toBeVisible();
  await expect(page.locator("canvas").first()).toBeVisible();
});

test("alerts can be created", async ({ page }) => {
  await login(page);
  await page.locator('[role="option"][data-symbol="AAA"]').click();
  await page.getByRole("button", { name: /^Riasztások|^Alerts/ }).first().click();
  await page.getByRole("button", { name: /New alert/ }).click();
  await page.getByRole("button", { name: /Mentés|Save/ }).click();
  await expect(page.locator(".drawer")).toContainText(/élesítve|armed/);
});

test("visual: main view resembles the reference layout", async ({ page }) => {
  await login(page);
  await page.locator('[role="option"][data-symbol="^IDX"]').click();
  await page.waitForTimeout(800);
  await page.screenshot({ path: "e2e/screenshots/main.png" });
  // layout checks mirroring the Apple Stocks reference: dark sidebar on the left, green/red pills
  const bg = await page.evaluate(() => getComputedStyle(document.querySelector(".sidebar")!).backgroundColor);
  expect(bg).not.toBe("rgb(255, 255, 255)");
  const sb = (await page.locator(".sidebar").boundingBox())!;
  expect(sb.x).toBe(0);
  expect(sb.width).toBeGreaterThan(260);
  await expect(page.locator(".sidebar .chip").first()).toBeVisible();
});
