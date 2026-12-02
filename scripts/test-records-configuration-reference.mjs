/** Configuration hub and setup pages against disposable local data. */
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const dir = "output/edrms-ui-refactor/screenshots/configuration-reference";
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const task = () => page.locator("[data-workspace-record-page]:visible");
const areas = [["File plan management", "classifications"], ["Data classes", "data-classes"], ["Descriptors", "descriptors"], ["Template fields", "fields"], ["Retention schedules", "retention-schedules"], ["Numbering rules", "numbering"]];
try {
  for (const width of [1440, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${base}/records/configuration`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await expect(page.getByRole("heading", { name: "Configurations", exact: true })).toBeVisible();
    for (const [name] of areas) await expect(page.getByRole("link", { name: new RegExp(name) })).toBeVisible();
    await expect(page.getByRole("link", { name: /Capture & OCR/ })).toHaveAttribute("href", "/records/capture");
    await expect(page.locator(".records-config-cards").getByRole("link", { name: /Integrations/ })).toHaveAttribute("href", "/records/integrations");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.screenshot({ path: `${dir}/landing-${width}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  for (const [name, kind] of areas) {
    await page.getByRole("link", { name: new RegExp(name) }).click();
    await expect(page.getByRole("heading", { name, exact: true }).first()).toBeVisible();
    await expect.poll(() => new URL(page.url()).searchParams.get("kind")).toBe(kind);
    if (kind === "classifications") await page.getByRole("button", { name: "List view" }).click();
    await expect(page.getByRole("textbox", { name: "Search configuration" })).toBeVisible();
    const add = page.getByRole("button", { name: kind === "numbering" ? "Add rule" : "Add entry", exact: true });
    await add.click();
    await expect(task().locator("form")).toBeVisible();
    await task().getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(task()).toHaveCount(0);
    await page.screenshot({ path: `${dir}/${kind}-1440.png`, fullPage: true });
    await page.getByRole("link", { name: "Configurations", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Configurations", exact: true })).toBeVisible();
  }
  await page.goto(`${base}/records/configuration?kind=classifications`, { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("heading", { name: "File plan management", exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "List view" }).click();
  await expect(page.locator("tbody tr").first().getByRole("button", { name: "Edit", exact: true })).toBeVisible();
  await page.locator("tbody tr").first().getByRole("button", { name: "Edit", exact: true }).click();
  await expect(task().getByLabel("Name", { exact: true })).not.toHaveValue("");
  await task().getByRole("button", { name: "Cancel", exact: true }).click();
  await page.setViewportSize({ width: 390, height: 900 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({ path: `${dir}/file-plan-390.png`, fullPage: true });
  assert.deepEqual(errors, []);
  console.log("PASS: responsive configuration hub, six setup pages, forms, return links and deep links.");
} finally { await browser.close(); }
