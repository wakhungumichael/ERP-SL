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
  await page.goto(`${base}/records`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await page.getByRole("button", { name: "Add document", exact: true }).first().click();
  const policy = page.getByRole("checkbox", { name: /Limit to roles with classified document permission/ });
  await expect(policy).toBeVisible();
  await policy.check();
  await expect(policy).toBeChecked();
  await expect(page.getByText("Only a user whose selected role has this permission", { exact: false })).toBeVisible();
  await page.goto(`${base}/records/governance`, { waitUntil: "domcontentloaded" });
  await page.getByText("How retention, holds and disposition work", { exact: true }).click();
  await expect(page.getByText(/Approval blocks retrieval but does not physically destroy stored files/)).toBeVisible();
  console.log("PASS classified capture option and governance guidance");
} finally { await browser.close(); }
