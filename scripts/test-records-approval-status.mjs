import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium, expect } from "@playwright/test";

const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addInitScript(token => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", route => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
try {
  const sourceResponse = await context.request.get(`${base}/api/records/documents/${auth.document}/`, { headers: { Authorization: `Token ${auth.token}` } });
  assert.equal(sourceResponse.status(), 200);
  const source = await sourceResponse.json();
  let approved = false;
  const item = { id: 991, title: "Test review", reference: "TEST-REVIEW", status: "pending", module_slug: "records", entity_type: "document", entity_id: source.id, metadata: {} };
  await page.route("**/api/records/documents/?**", route => route.fulfill({ json: { count: 1, results: [{ ...source, title: "Status test", record_status: "draft", workflow_status: approved ? "approved" : "in_progress" }], summary: {}, facets: { department: [] } } }));
  await page.route("**/api/platform/workflows/inbox/**", route => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith("/action/")) { approved = true; return route.fulfill({ json: { message: "Workflow completed" } }); }
    if (path.endsWith("/subject/")) return route.fulfill({ json: { data: { subject: { fields: {}, attachments: [] }, records_review: { votes: 0, required: 1 } } } });
    return route.fulfill({ json: { data: { results: approved ? [] : [item], pagination: { page: 1, total_pages: 1, total_count: approved ? 0 : 1 } } } });
  });
  await page.goto(`${base}/records`, { waitUntil: "domcontentloaded", timeout: 60000 });
  const row = page.getByRole("row").filter({ hasText: "Status test" });
  await expect(row).toContainText("Draft");
  await expect(row).toContainText(/in review/i);
  await expect(page.getByRole("columnheader", { name: "Record status" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: /Approval status/i })).toBeVisible();
  await page.locator('aside a[href="/workflows/approvals"]').first().click();
  await page.getByRole("button", { name: "Review", exact: true }).click();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Workflow completed")).toBeVisible();
  await page.getByRole("tab", { name: /^Documents/ }).click();
  await expect(row).toContainText("Approved");
  await expect(row).toContainText("Draft");
  console.log("PASS approval updates records while record status remains independent");
} finally { await browser.close(); }
