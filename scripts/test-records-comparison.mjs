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
  let available = false;
  await page.route("**/api/records/documents/*/compare/**", route => route.fulfill({ json: available ? {
    text_available: true, truncated: false, note: "Text differences only. Formatting, images and signatures require visual review.",
    counts: { added: 1, removed: 0, modified: 1 },
    changes: [{ type: "modified", before: "Old clause", after: "New clause" }, { type: "added", before: "", after: "New paragraph" }],
  } : {
    diff: "", text_available: false, truncated: false, changes: [], counts: null, note: "Text is not available for both versions. Compare the previews below. Scanned pages need OCR before their words can be compared.",
  } }));
  await page.goto(`http://127.0.0.1:5181/records/${auth.document}?tab=versions`, { waitUntil: "domcontentloaded", timeout: 90000 });
  await page.getByRole("button", { name: "Compare versions", exact: true }).click();
  const dialog = page.locator("[data-workspace-record-page]:visible");
  await expect(dialog.getByRole("heading", { name: "Version comparison" })).toBeVisible();
  await dialog.getByLabel("Left version", { exact: true }).click();
  await page.getByRole("option", { name: /^Version 1:/ }).click();
  await dialog.getByLabel("Right version", { exact: true }).click();
  await page.getByRole("option", { name: /^Version 2:/ }).click();
  await expect(dialog.getByText(/Scanned pages need OCR/)).toBeVisible();
  await expect(dialog.getByLabel("Left version preview")).toBeVisible();
  await expect(dialog.getByLabel("Right version preview")).toBeVisible();
  await expect(dialog.locator("canvas[data-rendered-page='1']")).toHaveCount(2);
  await expect(dialog.getByText("No differences were found in the recognised words.")).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "View changes" })).toBeDisabled();
  available = true;
  await dialog.getByRole("button", { name: "Swap versions" }).click();
  await expect(dialog.getByText("1 Added", { exact: false })).toBeVisible();
  await dialog.getByRole("button", { name: "View changes" }).click();
  await expect(dialog.getByLabel("Selected text change")).toContainText("Old clause");
  await dialog.getByRole("button", { name: "Next change" }).click();
  await expect(dialog.getByLabel("Selected text change")).toContainText("New paragraph");
  await dialog.getByRole("button", { name: "Previous change" }).click();
  await expect(dialog.getByLabel("Selected text change")).toContainText("New clause");
  await dialog.getByRole("button", { name: "More actions", exact: true }).click();
  await expect(page.getByRole("button", { name: "Download version 1" })).toBeVisible();
  const [report] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Export comparison report" }).click(),
  ]);
  assert.match(readFileSync(await report.path(), "utf8"), /Old clause/);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Export comparison report" })).toHaveCount(0);
  mkdirSync("output/edrms-ui-refactor/screenshots", { recursive: true });
  await page.screenshot({ path: "output/edrms-ui-refactor/screenshots/comparison-text-changes.png" });
  await dialog.getByRole("button", { name: "Side by side", exact: true }).click();
  await expect(dialog.getByLabel("Side-by-side version previews")).toBeVisible();
  await expect(dialog.locator("canvas[data-rendered-page='1']")).toHaveCount(2);
  await dialog.getByLabel("Sync zoom").check();
  await dialog.getByLabel("Left version preview").getByRole("button", { name: "Zoom in" }).click();
  await expect(dialog.getByLabel("Right version preview").getByText("125%")).toBeVisible();
  await dialog.getByLabel("Sync scrolling").check();
  await dialog.getByLabel("Left version preview").locator(".records-file-preview").evaluate(el => { el.scrollTop = 100; el.dispatchEvent(new Event("scroll")); });
  await expect.poll(() => dialog.getByLabel("Right version preview").locator(".records-file-preview").evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  await dialog.getByLabel("Left version preview").getByRole("button", { name: "Zoom out" }).click();
  await dialog.getByLabel("Sync scrolling").uncheck();
  await dialog.getByLabel("Sync zoom").uncheck();
  await dialog.locator(".records-file-preview").evaluateAll(items => items.forEach(el => { el.scrollTop = 0; }));
  for (const [width, height] of [[1280, 720], [1366, 768], [1920, 1080]]) {
    await page.setViewportSize({ width, height });
    const left = await dialog.getByLabel("Left version preview").boundingBox();
    const right = await dialog.getByLabel("Right version preview").boundingBox();
    assert.ok(Math.abs(left.y - right.y) < 2, "Viewer panels align");
    assert.ok(left.y + left.height <= height + 2, `Viewers fit the ${width}x${height} workspace`);
  }
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.screenshot({ path: "output/edrms-ui-refactor/screenshots/comparison-side-by-side.png" });
  await dialog.getByRole("button", { name: "Version details", exact: true }).click();
  await expect(dialog.getByRole("cell", { name: "Filename", exact: true }).or(dialog.getByRole("rowheader", { name: "Filename", exact: true }))).toBeVisible();
  await page.screenshot({ path: "output/edrms-ui-refactor/screenshots/comparison-version-details.png" });
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "Mobile layout stays within the viewport");
  assert.deepEqual(errors, []);
  console.log("PASS: fallback previews, change counts and navigation, swap, download options and mobile layout.");
} finally {
  await browser.close();
}
