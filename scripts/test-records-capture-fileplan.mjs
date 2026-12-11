/** Responsive configuration navigation and hierarchy, using disposable local fixtures. */
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const dir = "output/edrms-ui-refactor/screenshots/capture-fileplan";
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
try {
  await page.route("**/api/records/capture-health/", (route) => route.fulfill({ json: { ocr_engine: "ready", pdf_renderer: "ready", languages: ["eng", "swa", "osd"], office_converter: "missing", folder_aliases: [] } }));
  await page.route("**/api/records/capture-queue-health/", (route) => route.fulfill({json:{waiting:true,needs_attention:true,partially_searchable:true}}));
  let stations = [];
  await page.route("**/api/records/scanner-stations/**", async (route) => {
    const request = route.request();
    if (request.method() === "POST") {
      assert.equal(request.postDataJSON().name, "Test station");
      assert.equal(request.postDataJSON().connection_type, "network");
      assert.equal(request.postDataJSON().device, "airscan:e0:test");
      stations = [{ id: 42, name: "Test station", connection_type: "network", adapter: "sane", device: "airscan:e0:test", last_seen: null }];
      return route.fulfill({ json: { station_key: "fixture-key" } });
    }
    if (request.method() === "DELETE") { stations = []; return route.fulfill({ status: 204 }); }
    return route.fulfill({ json: stations });
  });
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`${base}/records/configuration`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.locator(".records-config-cards").getByRole("link", { name: /Capture & OCR/ }).click();
    await expect(page.getByRole("heading", { name: "Scanner & OCR", exact: true })).toBeVisible();
    await expect(page.locator("aside").getByRole("link", { name: "Scanner & OCR", exact: true })).toHaveCount(0);
    for (const [name, heading] of [["Scanner connections", "Scanner connections"], ["OCR settings", "OCR settings"], ["OCR languages", "OCR languages"], ["Capture profiles", "Capture profiles"]]) {
      await page.locator(".records-config-cards").getByRole("link", { name: new RegExp(name) }).click();
      await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${heading} overflows at ${width}`);
      if (name === "Scanner connections") {
        await expect(page.getByRole("button", { name: "Add scanner" })).toBeVisible();
        if (width === 1440) {
          await page.getByRole("button", { name: "Add scanner" }).click();
          await page.getByLabel("Scanner name").fill("Test station");
          await page.getByRole("combobox", { name: "Connection type", exact: true }).click();
          await page.getByRole("option", { name: "Network scanner", exact: true }).click();
          await page.getByRole("combobox", { name: "Workstation driver", exact: true }).click();
          await page.getByRole("option", { name: "Linux SANE", exact: true }).click();
          await page.getByLabel("Device ID").fill("airscan:e0:test");
          await page.getByLabel("Private output folder on workstation").fill("/private/scans");
          await page.getByRole("button", { name: "Register scanner" }).click();
          const config = JSON.parse(await page.getByLabel("Scanner workstation configuration").inputValue());
          assert.equal(config.station_key, "fixture-key");
          assert.equal(config.device, "airscan:e0:test");
          await page.getByRole("button", { name: "Done", exact: true }).click();
          await expect(page.getByText("airscan:e0:test")).toBeVisible();
          await expect(page.getByText("Offline", { exact: true })).toBeVisible();
          await page.getByRole("button", { name: "Revoke connection" }).click();
          await expect(page.getByText("No scanner workstation registered.")).toBeVisible();
        }
      }
      if (name === "OCR settings") {
        await expect(page.getByText("Text recognition tools are available on this server")).toBeVisible();
        await expect(page.getByRole("heading", {name:"Files being prepared"})).toBeVisible();
        await expect(page.getByText(/Some files are waiting/)).toBeVisible();
        await expect(page.getByText(/Some files could not be prepared/)).toBeVisible();
        await expect(page.getByText(/Some files are only partly searchable/)).toBeVisible();
      }
      if (name === "OCR languages") { await expect(page.getByText(/English \(eng\), Swahili \(swa\)/)).toBeVisible(); await expect(page.getByRole("heading", { name: "Languages by capture profile" })).toBeVisible(); }
      if (name === "Capture profiles") { await page.getByRole("button", { name: "Add capture profile" }).click(); await expect(page.getByRole("combobox", { name: "Text recognition language" })).toBeVisible(); await page.getByRole("button", { name: "Cancel", exact: true }).click(); }
      await page.screenshot({ path: `${dir}/${name.replaceAll(" ", "-")}-${width}.png`, fullPage: true });
      await page.getByRole("link", { name: "Scanner & OCR", exact: true }).click();
    }
    await page.goto(`${base}/records/configuration?kind=classifications`, { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("button", { name: "List view" })).toBeVisible();
    const tree = page.getByRole("tree", { name: "File plan locations" });
    const root = tree.getByRole("treeitem").first();
    await expect(root).toBeVisible();
    const expander = root.getByRole("button", { name: /^Expand / });
    if (await expander.count()) { await expander.click(); await expect(root).toHaveAttribute("aria-expanded", "true"); await expect(tree.getByRole("treeitem").nth(1)).toBeVisible(); }
    const collapse = root.getByRole("button", { name: /^Collapse / });
    if (await collapse.count()) { await collapse.click(); await expect(root).toHaveAttribute("aria-expanded", "false"); await root.getByRole("button", { name: /^Expand / }).click(); await expect(root).toHaveAttribute("aria-expanded", "true"); }
    await root.getByRole("button").last().click();
    const summary = page.getByRole("region", { name: "Selected classification" });
    await expect(summary.getByRole("button", { name: "Edit classification" })).toBeVisible();
    await page.screenshot({ path: `${dir}/file-plan-${width}.png`, fullPage: true });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.getByRole("button", { name: "List view" }).click();
    await expect(tree).toHaveCount(0);
    await expect(page.getByRole("textbox", { name: "Search configuration" })).toBeVisible();
    await page.getByRole("button", { name: "File plan view" }).click();
    await expect(tree).toBeVisible();
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/records/configuration`, { waitUntil: "domcontentloaded" });
  await page.locator(".records-config-cards").getByRole("link", { name: /Integrations/ }).click();
  await expect(page.getByRole("heading", { name: "Integrations", exact: true })).toBeVisible();
  await expect(page.locator("aside a[href='/records/integrations']")).toHaveCount(0);
  await expect(page.getByLabel("Microsoft directory (tenant) ID")).toHaveCount(0);
  await page.getByRole("button", { name: "Add integration" }).click();
  await expect(page.getByLabel("External system name")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Microsoft 365", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Microsoft 365", exact: true })).toBeVisible();
  await expect(page.getByText("Outlook and Microsoft Office", { exact: true })).toBeVisible();
  assert.deepEqual(errors, []);
  console.log("PASS: capture configuration navigation and expandable file-plan preview at desktop and phone widths.");
} finally { await browser.close(); }
