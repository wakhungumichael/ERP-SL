/** Local registry acceptance; illustrative rows are intercepted, never saved. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1698, height: 1000 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const dir = "output/edrms-ui-refactor/screenshots/registry-reference";
mkdirSync(dir, { recursive: true });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const button = (name) => page.getByRole("button", { name, exact: true });
const status = () => page.getByRole("combobox", { name: "Correspondence status", exact: true });
const table = () => page.getByRole("table", { name: "Correspondence register", exact: true });
const task = () => page.locator("[data-workspace-record-page]:visible");
async function api(path) {
  const response = await context.request.get(base + "/api/records/" + path, { headers: { Authorization: `Token ${auth.token}` } });
  assert.equal(response.status(), 200);
  return response.json();
}
async function ready() {
  await expect(page.getByRole("heading", { name: "Digital registry", exact: true })).toBeVisible();
  await expect.poll(() => table().locator("tbody").innerText()).not.toContain("Loading");
}
try {
  await page.goto(base + "/records/registry?page_size=10", { waitUntil: "domcontentloaded", timeout: 60000 });
  await ready();
  assert.deepEqual(await page.locator(".records-registry:visible").getByRole("tab").allTextContents(), ["All correspondence", "Incoming", "Outgoing", "Internal"]);
  await expect(page.getByRole("complementary", { name: "File plan explorer" })).toHaveCount(0);
  for (const label of ["Register correspondence", "Scan document", "Add multiple documents", "Filters", "Saved views", "Choose displayed columns", "Save search", "Export register", "Refresh records", "Print displayed rows"])
    await expect(button(label)).toBeVisible();
  assert.deepEqual(await table().getByRole("columnheader").allTextContents().then((items) => items.map((item) => item.trim())), ["Reference", "Subject", "Assigned to", "Due date", "Status", "Actions"]);
  for (const state of ["pending", "overdue", "completed", "all"]) {
    await status().click();
    await page.getByRole("option", { name: state === "all" ? "All statuses" : state[0].toUpperCase() + state.slice(1), exact: true }).click();
    await expect.poll(() => new URL(page.url()).searchParams.get(state)).toBe(state === "all" ? null : "true");
    const actual = await api(`documents/?registry=true&page_size=10&${state === "all" ? "" : state + "=true"}`);
    await expect.poll(() => table().locator("tbody tr").count()).toBe(actual.results.length || 1);
    if (actual.count) await expect(page.locator(".erp-pagination-count:visible")).toContainText(`of ${actual.count.toLocaleString()} entries`);
  }
  await page.getByRole("tab", { name: "Outgoing", exact: true }).click();
  await button("Register correspondence").click();
  await expect(task().getByRole("heading", { name: "Register correspondence", exact: true })).toBeVisible();
  await expect(task().getByRole("combobox", { name: "Correspondence register", exact: true })).toContainText("Outgoing");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await button("Back").click();
  await button("Scan document").click();
  await expect(task().getByRole("heading", { name: "Scan document", exact: true })).toBeVisible();
  await button("Back").click();
  await button("Add multiple documents").click();
  await expect(task().getByRole("heading", { name: "Add multiple documents", exact: true })).toBeVisible();
  await button("Back").click();
  await button("Save search").click();
  await expect(task().getByRole("heading", { name: "Save current search", exact: true })).toBeVisible();
  await button("Back").click();
  await page.getByRole("tab", { name: "All correspondence", exact: true }).click();
  await button("Choose displayed columns").click();
  await page.getByRole("menuitemcheckbox", { name: "Direction", exact: true }).click();
  await page.keyboard.press("Escape");
  await expect(table().getByRole("columnheader", { name: "Direction", exact: true })).toBeVisible();
  await button("Choose displayed columns").click();
  await page.getByRole("menuitemcheckbox", { name: "Direction", exact: true }).click();
  await page.keyboard.press("Escape");
  await button("Filters").click();
  await page.getByRole("checkbox", { name: "Show file-plan explorer", exact: true }).check();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("complementary", { name: "File plan explorer" })).toBeVisible();
  await button("Collapse file plan").click();
  const download = page.waitForEvent("download");
  await button("Export register").click();
  assert.equal((await download).suggestedFilename(), "correspondence-register.csv");
  await button("Print displayed rows").click();
  await expect(page.frameLocator("iframe").getByRole("table")).toBeAttached();
  console.log("PASS: live registry controls, API-filter counts, capture defaults/page navigation, columns, optional explorer and register export/print.");

  const source = await api(`documents/${auth.document}/`);
  const fixture = [
    { reference: "REG/0014", title: "Inspection request", assigned: "Operations", due: "2099-11-28", completed: null },
    { reference: "REG/0013", title: "Request for information", assigned: "Legal", due: "2020-11-25", completed: null },
    { reference: "REG/0012", title: "Stakeholder correspondence", assigned: "", due: "2099-11-30", completed: null },
  ].map((item, i) => ({ ...source, id: 98000 + i, reference: item.reference, title: item.title, registry: { direction: "incoming", assigned_to: null, assigned_to_name: "", assigned_department: item.assigned, due_date: item.due, completed_at: item.completed } }));
  let fail = false;
  await page.route("**/api/records/documents/?*", async (route) => {
    if (fail) return route.fulfill({ status: 500, json: { detail: "Registry unavailable for this test" } });
    const params = new URL(route.request().url()).searchParams;
    const size = Number(params.get("page_size")) || 25;
    const current = Number(params.get("page")) || 1;
    return route.fulfill({ json: { count: 63, next: current * size < 63 ? "next" : null, previous: current > 1 ? "previous" : null, results: params.get("q") === "none" ? [] : fixture, summary: { pending: 62, overdue: 1 }, facets: {} } });
  });
  await page.goto(base + "/records/registry?direction=incoming&page_size=25", { waitUntil: "domcontentloaded" });
  await ready();
  await expect(table().getByText("Assigned", { exact: true })).toHaveCount(1);
  await expect(table().getByText("Overdue", { exact: true })).toHaveCount(1);
  await expect(table().getByText("Pending", { exact: true })).toHaveCount(1);
  await button("Subject").click();
  await expect.poll(() => new URL(page.url()).searchParams.get("ordering")).toBe("title");
  await button("Next").click();
  await expect(page.locator(".erp-pagination-count:visible")).toHaveText("Showing 26–50 of 63 entries");
  const returnUrl = page.url();
  await page.getByRole("link", { name: "REG/0014", exact: true }).click();
  // Fixture IDs intentionally are not real records; the return URL is still encoded.
  await expect.poll(() => new URL(page.url()).searchParams.get("return")).toBe(new URL(returnUrl).pathname + new URL(returnUrl).search);
  await page.goto(returnUrl, { waitUntil: "domcontentloaded" });
  await ready();
  for (const width of [1698, 1366, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    await expect(status()).toBeVisible();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${width}px viewport overflow`);
    await page.locator("[data-workspace-scroll]:visible").evaluate((node) => node.scrollTop = 0);
    await page.screenshot({ path: `${dir}/registry-${width}.png`, timeout: 15000 });
  }
  await page.getByRole("textbox", { name: "Search correspondence", exact: true }).fill("none");
  await expect(table().getByText("No correspondence found", { exact: true })).toBeVisible();
  fail = true;
  await button("Refresh records").click();
  await expect(page.getByRole("alert").filter({ hasText: "Registry unavailable" })).toBeVisible();
  fail = false;
  await button("Try again").click();
  await expect(page.getByRole("alert").filter({ hasText: "Registry unavailable" })).toHaveCount(0);
  assert.deepEqual(errors, []);
  console.log("PASS: screenshot alignment, status distinctions, URL sort/page/return context, 320-1698px bounds and empty/error/retry states.");
} catch (error) {
  await page.screenshot({ path: `${dir}/failure.png`, timeout: 15000 }).catch(() => {});
  throw error;
} finally { await browser.close(); }
