/** Governance layout and navigation using intercepted records, against disposable local data. */
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const dir = "output/edrms-ui-refactor/screenshots/governance-reference";
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
try {
  const response = await context.request.get(`${base}/api/records/documents/${auth.document}/`, { headers: { Authorization: `Token ${auth.token}` } });
  assert.equal(response.status(), 200);
  const source = await response.json();
  const doc = { ...source, reference: "KSB/FIN/2021/006", title: "Imprest application", classification_code: "FIN-01", retention_due: "2026-11-30", record_status: "record", legal_hold: true, active_hold_summary: { reason: "Audit inquiry", count: 2 } };
  await page.route("**/api/records/documents/?**", (route) => {
    const url = new URL(route.request().url());
    if (!url.searchParams.has("governance")) return route.continue();
    return route.fulfill({ json: { count: 1, results: [doc], summary: {} } });
  });
  await page.route("**/api/records/governance/history/**", (route) => route.fulfill({ json: { count: 1, results: [{ id: 9, document_id: doc.id, reference: doc.reference, title: doc.title, action: "archive", created_at: "2026-10-15T09:00:00Z" }] } }));
  for (const width of [1440, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${base}/records/governance?queue=due`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await expect(page.getByRole("heading", { name: "Disposition & holds" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Search work queue" })).toHaveCount(1);
    await expect(page.getByPlaceholder("Search displayed records...")).toHaveCount(0);
    await expect(page.getByRole("table", { name: "Retention due" })).toContainText("FIN-01");
    await expect(page.getByRole("columnheader", { name: "Reference" })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Document" })).toBeVisible();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `viewport overflow at ${width}`);
    await page.screenshot({ path: `${dir}/due-${width}.png`, fullPage: true });
    await page.getByRole("tab", { name: "Active legal holds" }).click();
    await expect(page.getByRole("table", { name: "Active legal holds" })).toContainText("Audit inquiry");
    await expect(page.getByRole("table", { name: "Active legal holds" })).toContainText("+1 more");
    await expect(page.getByRole("link", { name: "Manage holds" })).toHaveAttribute("href", /tab=protection/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.screenshot({ path: `${dir}/holds-${width}.png`, fullPage: true });
    await page.getByRole("tab", { name: "Archive & disposition history" }).click();
    await expect(page.getByRole("table", { name: "Archive and disposition history" })).toContainText("Archived");
    await expect(page.getByRole("columnheader", { name: "Date" })).toBeVisible();
    await expect(page.getByRole("link", { name: doc.reference })).toHaveAttribute("href", /tab=history/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.screenshot({ path: `${dir}/history-${width}.png`, fullPage: true });
    await page.getByRole("tab", { name: "Awaiting second officer" }).click();
    await expect(page.getByRole("table", { name: "Disposition requests" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Review", exact: true })).toHaveAttribute("href", /tab=readiness/);
  }
  assert.deepEqual(errors, []);
  console.log("PASS: four governance views, hold summary, document action links and desktop/phone bounds.");
} finally { await browser.close(); }
