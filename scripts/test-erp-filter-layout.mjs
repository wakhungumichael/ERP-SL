import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1366, height: 900 } });
await context.addInitScript(token => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", route => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", error => errors.push(error.message));
try {
  for (const path of ["/records/registry", "/records"]) {
    await page.goto("http://127.0.0.1:5181" + path, { waitUntil: "domcontentloaded", timeout: 90000 });
    await page.getByRole("button", { name: "Filters", exact: true }).click();
    const panel = page.locator(".records-repository-filter-panel:visible");
    const first = await panel.getByLabel("Saved search", { exact: true }).boundingBox();
    const second = await panel.getByLabel("Department", { exact: true }).boundingBox();
    assert.ok(Math.abs(first.y - second.y) < 3 && second.x > first.x, "Desktop filters sit in two columns");
    await panel.getByLabel("Approval status", { exact: true }).click();
    await page.getByRole("option", { name: "Approved", exact: true }).click();
    await expect.poll(() => new URL(page.url()).searchParams.get("workflow_status")).toBe("approved");
    await panel.getByRole("button", { name: "Clear filters" }).click();
    await expect.poll(() => new URL(page.url()).searchParams.get("workflow_status")).toBe(null);
    const bounds = await panel.boundingBox();
    assert.ok(bounds.y + bounds.height <= 900, "Filter panel stays inside the viewport");
    const finalField = panel.getByLabel(path.endsWith("registry") ? "Direction" : "Metadata attribute", { exact: true });
    await finalField.scrollIntoViewIfNeeded();
    await expect(finalField).toBeInViewport();
    await expect(panel.getByRole("button", { name: "Clear filters" })).toBeInViewport();
    await panel.evaluate(el => { el.scrollTop = 0; });
    if (path.endsWith("registry")) {
      mkdirSync("output/edrms-ui-refactor/screenshots", { recursive: true });
      await page.screenshot({ path: "output/edrms-ui-refactor/screenshots/filter-layout.png" });
    }
  }
  await page.setViewportSize({ width: 390, height: 844 });
  const panel = page.locator(".records-repository-filter-panel:visible");
  const first = await panel.getByLabel("Saved search", { exact: true }).boundingBox();
  const second = await panel.getByLabel("Department", { exact: true }).boundingBox();
  assert.ok(second.y > first.y && Math.abs(second.x - first.x) < 3, "Mobile filters stack");
  assert.ok(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1), "Filter panel does not overflow horizontally");
  await page.keyboard.press("Escape");
  await page.goto("http://127.0.0.1:5181/accounting/transactions", { waitUntil: "domcontentloaded", timeout: 90000 });
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.getByRole("button", { name: "Filters", exact: true }).click();
  const shared = page.locator(".erp-toolbar-filter-panel:visible");
  await expect(shared).toBeVisible();
  assert.equal(await shared.evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length), 2);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(await shared.evaluate(el => getComputedStyle(el).gridTemplateColumns.split(" ").length), 1);
  assert.deepEqual(errors, []);
  console.log("PASS: registry, documents and shared ERP filters; desktop/mobile layout and filter/reset behaviour.");
} finally {
  await browser.close();
}
