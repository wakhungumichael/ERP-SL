/** Document layout acceptance against disposable local data; visual states are intercepted. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const dir = "output/edrms-ui-refactor/screenshots/detail-reference";
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1698, height: 1100 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const button = (name) => page.getByRole("button", { name, exact: true });
const task = () => page.locator("[data-workspace-record-page]:visible");
const canvas = () => page.locator('.records-document-preview canvas[data-rendered-page="1"]');
const more = () => button("More document actions").click();
const section = async (name) => { await button("More document sections").click(); await page.getByRole("navigation", { name: "More document sections" }).getByRole("button", { name, exact: true }).click(); };
const overflow = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "Page stays inside viewport");
try {
  const response = await context.request.get(`${base}/api/records/documents/${auth.document}/`, { headers: { Authorization: `Token ${auth.token}` } });
  assert.equal(response.status(), 200);
  const source = await response.json();
  const returnPath = "/records?q=agreement&page=1&page_size=10&ordering=-title";
  await page.goto(`${base}/records/${auth.document}?return=${encodeURIComponent(returnPath)}`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await expect(page.getByRole("heading", { name: source.title, exact: true })).toBeVisible();
  await expect(canvas()).toBeVisible();
  console.log("Preview rendered");
  await expect(page.getByRole("tab", { name: "Details", exact: true })).toBeVisible();
  const width = await canvas().evaluate((el) => el.width);
  await button("Zoom in").click();
  await expect.poll(() => canvas().evaluate((el) => el.width)).toBeGreaterThan(width);
  await button("Zoom out").click();
  await button("Rotate").click();
  await expect.poll(() => canvas().evaluate((el) => el.width)).not.toBe(width);
  console.log("Zoom and rotation checked");
  await button("Fullscreen").click();
  await expect.poll(() => page.evaluate(() => !!document.fullscreenElement)).toBe(true);
  await page.evaluate(() => document.exitFullscreen());
  console.log("Fullscreen checked");
  if (source.can_edit && ["draft", "registered"].includes(source.record_status) && source.workflow_status !== "in_progress") {
    await button("Edit details").click();
    await expect(task().getByRole("heading", { name: "Save document details" })).toBeVisible();
    await button("Back").click();
    await button("Upload new version").click();
    await expect(task().getByRole("heading", { name: "Upload new version" })).toBeVisible();
    await expect(page.locator('.records-document-action-popover[data-state="open"]')).toHaveCount(0);
    await button("Back").click();
  }
  for (const [name, tab] of [["Additional details", "additional"], ["Correspondence", "registry"], ["Links", "links"], ["Access & holds", "protection"], ["Next steps", "readiness"]]) {
    await section(name);
    assert.equal(new URL(page.url()).searchParams.get("tab"), tab);
    await expect(page.getByRole("navigation", { name: "More document sections" })).toHaveCount(0);
    await expect(page.locator(".records-document-panel").getByRole("tabpanel")).toBeVisible();
  }
  await button("View next steps").click();
  await expect(task().getByRole("heading", { name: "Next steps", exact: true })).toBeVisible();
  await button("Back").click();
  assert.equal(new URL(page.url()).searchParams.get("tab"), "readiness");
  await page.getByRole("tab", { name: "Details", exact: true }).click();
  await button("Next key document details page").click();
  await expect(page.getByLabel("Key document details", { exact: true })).toContainText("Owner");
  await button("Previous key document details page").click();
  await page.getByRole("tab", { name: "Versions", exact: true }).click();
  await button("View version details").click();
  await expect(task().getByRole("heading", { name: /Version/ }).first()).toBeVisible();
  await button("Back").click();
  await expect(page.getByRole("tab", { name: "Versions", exact: true })).toHaveAttribute("data-state", "active");
  await button("Preview PDF").first().click();
  await expect(task()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(task()).toHaveCount(0);
  await button("Preview PDF").first().click();
  await expect(task()).toBeVisible();
  await button("Back").click();
  await page.getByRole("tab", { name: "History", exact: true }).click();
  await expect(page.locator(".records-document-panel").getByRole("tabpanel")).toBeVisible();
  await page.getByRole("navigation", { name: "Document breadcrumb" }).getByRole("link").click();
  await expect.poll(() => Object.fromEntries(new URL(page.url()).searchParams)).toEqual(Object.fromEntries(new URLSearchParams(returnPath.split("?")[1])));
  console.log("PASS: real private PDF controls/fullscreen, detail panels, edit/upload task pages, full PDF viewer and filtered return path.");

  let state = { ...source, title: "Incoming inspection request", reference: "KSB/REG/2026/0014", record_status: "registered", workflow_status: "draft", can_edit: true, department: "Registry", classification: null, classification_code: "Correspondence", owner_name: "Registry Officer", confidentiality: "internal", registered_at: "2026-11-26T09:00:00+03:00", legal_hold: false, checked_out_by: null, readiness: { registration: {}, submission: {}, disposition: [], disposition_requested_by: null } };
  await page.route(`**/api/records/documents/${auth.document}/`, (route) => route.fulfill({ json: state }));
  await page.route("**/api/platform/workflows/requirement/**", (route) => route.fulfill({ json: { required: true, can_forward: true, in_progress: false } }));
  const open = async () => { await page.goto(`${base}/records/${auth.document}`, { waitUntil: "domcontentloaded" }); await expect(page.getByRole("heading", { name: state.title, exact: true })).toBeVisible(); };
  for (const width of [1698, 1366, 768, 390, 320]) {
    await page.setViewportSize({ width, height: width < 500 ? 900 : 1100 });
    console.log(`Checking document ${width}`);
    await open();
    await expect(canvas()).toBeVisible();
    await expect(button("Submit for approval")).toBeVisible();
    await overflow();
    if (width >= 1366) {
      const viewer = await page.locator(".records-document-viewer").boundingBox();
      const panel = await page.locator(".records-document-panel").boundingBox();
      assert.ok(viewer.width > panel.width * 1.5);
      assert.ok(Math.abs(viewer.y - panel.y) < 2);
    }
    const nested = await page.locator(".records-document-preview").evaluate((el) => el.scrollHeight > el.clientHeight + 2);
    assert.equal(nested, false, "Document uses the main page's vertical scroll");
    await page.screenshot({ path: `${dir}/document-${width}.png`, fullPage: true, timeout: 15000 });
  }
  await page.setViewportSize({ width: 1366, height: 1000 });
  const originalVersions = state.versions;
  state = { ...state, versions: state.versions.map((version) => ({ ...version, original_name: "reference-office.docx" })) };
  await open();
  await more();
  await button("Edit in Word").click();
  await expect(task().getByRole("heading", { name: "Word editing", exact: true })).toBeVisible();
  await expect(page.locator('.records-document-action-popover[data-state="open"]')).toHaveCount(0);
  await button("Back").click();
  await expect(task()).toHaveCount(0);
  state = { ...state, versions: originalVersions };
  state = { ...state, workflow_status: "in_progress", can_edit: false, legal_hold: true, checked_out_by: 1 };
  await open();
  await expect(page.getByText(/Details and files are protected until review finishes/)).toBeVisible();
  await expect(page.getByText("Legal hold", { exact: true })).toBeVisible();
  await expect(button("Edit details")).toHaveCount(0);
  await more();
  await expect(button("Upload new version")).toHaveCount(0);
  await page.keyboard.press("Escape");
  state = { ...state, workflow_status: "draft", can_edit: true, legal_hold: false, checked_out_by: null, readiness: { ...state.readiness, submission: { "metadata.required": "Required information is missing." } } };
  await open();
  await expect(page.getByText("Approval needs attention", { exact: true })).toBeVisible();
  await button("Required: Required information is missing.").click();
  await expect(task()).toBeVisible();
  await button("Back").click();
  state = { ...state, record_status: "disposed", can_edit: false };
  await open();
  await expect(page.locator(".records-document-viewer")).toContainText("Retrieval blocked");
  await expect(page.locator(".records-document-preview canvas")).toHaveCount(0);
  assert.deepEqual(errors, []);
  console.log("PASS: screenshot composition at 320-1698px, bounded layout, visible blockers/holds, protected review and disposed-file restrictions.");
} catch (error) {
  await page.screenshot({ path: `${dir}/failure.png`, fullPage: true, timeout: 15000 }).catch(() => {});
  console.error(error);
  throw error;
} finally {
  await browser.close();
}
