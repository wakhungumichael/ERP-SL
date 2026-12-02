import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = "http://127.0.0.1:5181";
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext();
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
try {
  for (const [width, height] of [[1366,900],[768,600],[390,844],[320,568],[844,390]]) {
    await page.setViewportSize({width,height});
    await page.goto(`${base}/records/${auth.document}?tab=versions`, { waitUntil: "domcontentloaded", timeout: 60000 });
    await page.getByRole("button", {name:"Preview PDF",exact:true}).first().click();
    const task = page.locator("[data-workspace-record-page]:visible");
    await expect(task).toBeVisible();
    console.log(`PDF ${width}: ${await task.innerText()}`);
    await expect(task.locator("canvas[data-rendered-page]")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(task).toHaveCount(0);
    console.log(`PASS PDF ${width}`);
  }
  assert.deepEqual(errors, []);
} catch(error) {
  console.log(await page.locator("[data-workspace-record-page]:visible").innerText().catch(()=>"No task page"));
  console.log(errors);
  await page.screenshot({path:"output/edrms-ui-refactor/screenshots/detail-reference/pdf-failure.png",fullPage:true,timeout:15000});
  throw error;
} finally { await browser.close(); }
