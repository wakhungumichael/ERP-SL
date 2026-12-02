import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";

const base = "http://127.0.0.1:5181";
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
  for (const returnPath of ["/records", "/records/registry"]) {
    await page.goto(`${base}/records/${auth.document}?return=${encodeURIComponent(returnPath)}`, { waitUntil: "domcontentloaded" });
    const detail = page.locator(".records-document:visible");
    await expect(detail.getByLabel("Document statuses")).toBeVisible();
    await expect(detail.getByLabel("PDF pages")).toBeVisible();
    await expect(detail.getByRole("button", { name: "Go to page 1" })).toHaveAttribute("aria-current", "page");
    await expect(detail.locator('.records-document-preview canvas[data-rendered-page="1"]')).toBeVisible();
    await expect(detail.locator('.records-page-thumbnail canvas[data-thumbnail-page="1"]')).toBeVisible();
    for (const name of ["Details", "Versions", "History", "Access & holds"]) {
      await expect(detail.getByRole("tab", { name: new RegExp("^" + name) })).toBeVisible();
    }
    await expect(detail.getByRole("navigation", { name: "Document breadcrumb" }).getByRole("link")).toHaveAttribute("href", returnPath);
    await detail.getByRole("button", { name: "More document actions" }).click();
    await expect(page.getByRole("button", { name: "Download", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
  }
  mkdirSync("output/edrms-ui-refactor/screenshots/detail-reference", { recursive: true });
  await page.screenshot({ path: "output/edrms-ui-refactor/screenshots/detail-reference/new-layout.png" });
  execFileSync(".venv/Scripts/python.exe", ["-c", "from reportlab.pdfgen import canvas; p=canvas.Canvas('output/edrms-ui-refactor/thumbnail-test.pdf'); p.drawString(72,750,'First page'); p.showPage(); p.drawString(72,750,'Second page'); p.save()"]);
  const pdf = readFileSync("output/edrms-ui-refactor/thumbnail-test.pdf");
  await page.route("**/api/records/documents/*/versions/*/preview/", async route => {
    const response = await route.fetch();
    await route.fulfill({ response, body: pdf, headers: { ...response.headers(), "content-type": "application/pdf", "content-length": String(pdf.length) } });
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  const visibleDetail = page.locator(".records-document:visible");
  await visibleDetail.getByRole("button", { name: "Go to page 2" }).click();
  await expect(visibleDetail.locator('.records-document-preview canvas[data-rendered-page="2"]')).toBeVisible();
  await expect(visibleDetail.getByRole("button", { name: "Go to page 2" })).toHaveAttribute("aria-current", "page");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".records-document:visible").getByLabel("PDF pages")).toBeVisible();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), "Mobile page must not overflow horizontally");
  await page.getByRole("button", { name: /Pages \(/ }).click();
  await expect(page.getByRole("button", { name: "Go to page 1" })).toHaveCount(0);
  assert.deepEqual(errors, []);
  console.log("PASS: document and registry paths, statuses, PDF thumbnails, details tabs, download action and mobile layout.");
} finally {
  await browser.close();
}
