import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";

const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const expect = baseExpect.configure({ timeout: 30000 });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addInitScript(token => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", route => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const errors = [];
page.on("pageerror", error => errors.push(error.message));
mkdirSync("output/edrms-ui-refactor/screenshots/inspector", { recursive: true });
try {
  await page.route(`**/api/records/documents/${auth.document}/`, async route => {
    const response = await route.fetch();
    const data = await response.json();
    await route.fulfill({ response, json: { ...data, can_edit: true, record_status: "draft", workflow_status: "draft" } });
  });
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${base}/records?q=EDMS-DEMO-001`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.getByRole("button", { name: "More actions EDMS-DEMO-001" }).click();
    await page.getByRole("menuitem", { name: "Quick preview" }).click();
    const inspector = page.locator(".records-inspector-layout:visible");
    await expect(inspector.getByRole("heading", { name: "Quick inspector" })).toBeVisible();
    await expect(inspector.getByRole("heading", { name: "Record information" })).toBeVisible();
    await expect(inspector.getByRole("heading", { name: "Actions" })).toBeVisible();
    await expect(inspector.locator('canvas[data-rendered-page="1"]')).toBeVisible();
    await expect(inspector.getByRole("button", { name: "Next PDF page" })).toBeVisible();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `Inspector overflows at ${width}px`);
    await page.screenshot({ path: `output/edrms-ui-refactor/screenshots/inspector/inspector-${width}.png`, fullPage: true });
    await inspector.getByRole("tab", { name: "Details" }).click();
    await expect(inspector.getByRole("link", { name: "View full details" })).toBeVisible();
    await inspector.getByRole("tab", { name: /Versions/ }).click();
    await expect(inspector.getByRole("heading", { name: "Document versions" })).toBeVisible();
    await inspector.getByRole("tab", { name: "Approval trail" }).click();
    await expect(inspector.getByRole("heading", { name: "Approval trail" })).toBeVisible();
    await inspector.getByRole("tab", { name: "Related records" }).click();
    await expect(inspector.getByRole("heading", { name: "Related records" })).toBeVisible();
    await inspector.getByRole("tab", { name: "Legal holds" }).click();
    await expect(inspector.getByRole("heading", { name: "Legal holds" })).toBeVisible();
    if (width === 1440) {
      await inspector.getByRole("link", { name: "Edit metadata" }).click();
      await expect(page.getByRole("heading", { name: "Save document details" })).toBeVisible();
    } else {
      await inspector.getByRole("link", { name: "Place legal hold" }).click();
      await expect(page.getByRole("heading", { name: "Place legal hold" })).toBeVisible();
    }
  }
  assert.deepEqual(errors, []);
  console.log("PASS inspector preview, tabs, edit and legal-hold actions, and responsive layout");
} finally { await browser.close(); }
