/** Read-only local page-navigation checks; workflow fixture performs no decisions. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const dir = "output/edrms-ui-refactor/screenshots/page-actions";
mkdirSync(dir, { recursive: true });
const activePage = () => page.locator("[data-workspace-record-page]:visible");
const main = () => page.locator("[data-workspace-scroll]:visible");
const button = (name) => page.getByRole("button", { name, exact: true });
async function goto(path) { await page.goto(base + path, { waitUntil: "domcontentloaded", timeout: 60000 }); }
async function checkPage(name) {
  await expect(activePage()).toHaveCount(1);
  if (name) await expect(activePage().getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(button("Back")).toHaveCount(1);
  await expect(button("Previous page")).toHaveCount(0);
  await expect(button("Next page")).toHaveCount(0);
  await expect(main().locator(":scope>.erp-workspace")).toBeHidden();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
}
try {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    await goto("/records?ordering=title&page_size=25");
    await expect(page.getByRole("heading", { name: "Documents", exact: true })).toBeVisible();
    await expect(button("Back")).toHaveCount(0);
    for (const name of ["Add document", "Add multiple documents", "Scan document", "Save search"]) {
      await button(name).click();
      await checkPage(name === "Save search" ? "Save current search" : name);
      await page.screenshot({ path: `${dir}/${name.replaceAll(" ", "-")}-${width}.png`, timeout: 15000 });
      await button("Back").click();
      await expect(activePage()).toHaveCount(0);
      await expect(button(name)).toBeFocused();
    }
    await goto("/records/capture?section=profiles");
    await button("Add capture profile").click();
    await checkPage("Add capture profile");
    await page.getByLabel("Profile name", { exact: true }).fill("Unsaved navigation check");
    let confirmations = 0;
    page.once("dialog", (dialog) => { confirmations++; return dialog.dismiss(); });
    await button("Back").click();
    await expect(page.getByLabel("Profile name", { exact: true })).toHaveValue("Unsaved navigation check");
    assert.equal(confirmations, 1);
    page.once("dialog", (dialog) => { confirmations++; return dialog.accept(); });
    await button("Back").click();
    await expect(activePage()).toHaveCount(0);
    assert.equal(confirmations, 2);
    await goto("/records/configuration?kind=data-classes");
    await button("Add entry").click();
    await checkPage();
    await page.screenshot({ path: `${dir}/configuration-${width}.png`, timeout: 15000 });
    await button("Back").click();
    await expect(activePage()).toHaveCount(0);
    await goto("/records/home");
    await button("View history").click();
    await checkPage("Recently viewed documents");
    await button("Back").click();
    await expect(activePage()).toHaveCount(0);
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await goto("/records?page_size=100&ordering=title");
  await expect.poll(() => page.locator("tbody:visible").innerText()).not.toContain("Loading");
  await page.getByRole("button", { name: /^More actions / }).last().click();
  const scrollBefore = await main().evaluate((node) => node.scrollTop);
  await page.getByRole("menuitem", { name: "Quick preview", exact: true }).click();
  await checkPage("Quick inspector");
  await expect.poll(() => main().evaluate((node) => node.scrollTop)).toBe(0);
  await button("Back").click();
  await expect.poll(() => main().evaluate((node, previous) => Math.abs(node.scrollTop - previous), scrollBefore)).toBeLessThan(3);
  assert.ok(page.url().includes("ordering=title"));

  // Exercise nested review -> authenticated PDF -> review return without posting.
  const document = await context.request.get(`${base}/api/records/documents/${auth.document}/`, { headers: { Authorization: `Token ${auth.token}` } }).then((response) => response.json());
  const version = document.versions.find((version) => version.number === document.current_version);
  await page.route("**/api/platform/workflows/inbox/?*", (route) => route.fulfill({ json: { results: [{ id: 990001, reference: "Page navigation review", title: "Page navigation review", status: "pending" }], pagination: { page: 1, total_pages: 1, total_count: 1 } } }));
  await page.route("**/api/platform/workflows/inbox/990001/subject/", (route) => route.fulfill({ json: { subject: { fields: { title: document.title }, attachments: [{ name: version.original_name, url: version.download_url, version: version.number, authenticated: true }] }, records_review: { votes: 0, required: 1 } } }));
  await goto("/workflows/approvals?item=990001");
  await checkPage("Page navigation review");
  await expect(button("Defer")).toBeDisabled();
  await page.getByLabel("Reason for deferring", { exact: true }).fill("Waiting for supporting evidence");
  await expect(button("Defer")).toBeEnabled();
  await button("Preview submitted PDF").click();
  await checkPage();
  await expect(activePage().locator("canvas[data-rendered-page]")).toBeVisible();
  await page.screenshot({ path: `${dir}/nested-pdf.png`, timeout: 15000 });
  await button("Back").click();
  await checkPage("Page navigation review");
  await expect(page.getByLabel("Reason for deferring", { exact: true })).toHaveValue("Waiting for supporting evidence");
  page.once("dialog", (dialog) => dialog.accept());
  await button("Back").click();
  await expect(activePage()).toHaveCount(0);
  assert.deepEqual(errors, []);
  console.log("PASS: page-based EDRMS actions on desktop/phone, one Back control, no modal forms, focus/scroll restoration, single leave confirmations and nested pinned-file review return.");
} catch (error) {
  await page.screenshot({ path: `${dir}/failure.png`, timeout: 15000 }).catch(() => {});
  throw error;
} finally { await browser.close(); }
