/** UI acceptance with mocked Microsoft services against a disposable local database. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH || "output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ ...(process.env.RECORDS_TEST_BROWSER ? { executablePath: process.env.RECORDS_TEST_BROWSER } : { channel: "chrome" }), headless: true });
const context = await browser.newContext({ ignoreHTTPSErrors: new URL(base).protocol === 'https:', viewport: { width: 1366, height: 900 } });
await context.addInitScript(token => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", route => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", error => errors.push(error.message));
const headers = { Authorization: `Token ${auth.token}` };
try {
  const sourceResponse = await context.request.get(`${base}/api/records/documents/${auth.document}/`, { headers });
  assert.equal(sourceResponse.status(), 200);
  const source = await sourceResponse.json();
  let name = "fixture.docx";
  let legalHold = false;
  let sessions = [];
  let healthCalled = false;
  await page.route(`**/api/records/documents/${auth.document}/`, route => {
    const versions = source.versions.map(v => v.number === source.current_version ? { ...v, original_name: name } : v);
    return route.fulfill({ json: { ...source, versions, can_edit: true, record_status: "registered", workflow_status: "draft", legal_hold: legalHold } });
  });
  await page.route("**/api/records/microsoft/settings/", route => route.fulfill({ json: { office_enabled: true, outlook_enabled: false, connected: true, operator_ready: true, redirect_uri: "https://example.test/callback" } }));
  await page.route("**/api/records/microsoft/office-health/", route => { healthCalled = true; return route.fulfill({ json: { status: "reachable", note: "OneDrive responded for your account. Editing licence and save permissions still require a real editing test." } }); });
  await page.route(`**/api/records/documents/${auth.document}/office/`, route => {
    if (route.request().method() === "POST") {
      assert.equal(route.request().postDataJSON().consent, true);
      sessions = [{ id: 77, status: "ready", web_url: "https://example.sharepoint.com/test" }];
      return route.fulfill({ status: 201, json: sessions[0] });
    }
    return route.fulfill({ json: sessions });
  });
  await page.route("**/api/records/office-sessions/77/save/", route => {
    assert.equal(route.request().postDataJSON().reason, "Synthetic changes");
    sessions = [];
    return route.fulfill({ json: { id: 77, status: "closed" } });
  });
  for (const [extension, application] of [["docx", "Word"], ["xlsx", "Excel"], ["pptx", "PowerPoint"]]) {
    name = `fixture.${extension}`;
    await page.goto(`${base}/records/${auth.document}`, { waitUntil: "domcontentloaded", timeout: 90000 });
    await page.getByRole("button", { name: "More document actions" }).click();
    await page.getByRole("button", { name: `Edit in Microsoft 365 (${application})`, exact: true }).click();
    const task = page.locator("[data-workspace-record-page]:visible");
    await expect(task.getByRole("heading", { name: `${application} editing in Microsoft 365` })).toBeVisible();
    if (extension === "docx") {
      await task.getByRole("checkbox").check();
      await task.getByRole("button", { name: "Prepare Office working copy" }).click();
      await expect(task.getByRole("link", { name: "Open Office working copy" })).toHaveAttribute("href", "https://example.sharepoint.com/test");
      await task.getByLabel("Reason for Office changes").fill("Synthetic changes");
      await task.getByRole("button", { name: "Save edited version to EDRMS" }).click();
      await expect(task.getByRole("status")).toContainText("Office session completed");
    }
    await task.getByRole("button", { name: "Back", exact: true }).click();
  }
  name = "fixture.docx";
  legalHold = true;
  sessions = [{ id: 77, status: "ready", web_url: "https://example.sharepoint.com/test" }];
  await page.goto(`${base}/records/${auth.document}`, { waitUntil: "domcontentloaded", timeout: 90000 });
  await page.getByRole("button", { name: "More document actions" }).click();
  await page.getByRole("button", { name: "Manage Microsoft 365 session" }).click();
  const heldTask = page.locator("[data-workspace-record-page]:visible");
  await expect(heldTask.getByRole("link", { name: "Open Office working copy" })).toHaveCount(0);
  await expect(heldTask.getByRole("button", { name: "Save edited version to EDRMS" })).toBeDisabled();
  await expect(heldTask.getByRole("button", { name: "Cancel working copy" })).toBeEnabled();
  await heldTask.getByRole("button", { name: "Back", exact: true }).click();
  await page.goto(`${base}/records/integrations?section=microsoft`, { waitUntil: "domcontentloaded", timeout: 90000 });
  await page.getByRole("button", { name: "Test OneDrive connection" }).click();
  await expect(page.getByText(/Editing licence and save permissions still require/)).toBeVisible();
  assert.ok(healthCalled);
  assert.deepEqual(errors, []);
  console.log("PASS: Word, Excel and PowerPoint actions, synthetic session save and real-check UI; all Microsoft responses were mocked.");
} finally { await browser.close(); }
