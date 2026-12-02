import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
const auth = JSON.parse(
  readFileSync("output/edrms-ui-refactor/auth.json", "utf8"),
);
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  auth.token,
);
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
page.setDefaultNavigationTimeout(60000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const dir = "output/edrms-ui-refactor/screenshots/compact-layout";
mkdirSync(dir, { recursive: true });
const active = () => page.locator("[data-workspace-scroll]:visible");
async function checkHeading() {
  const heading = active().getByRole("heading", { level: 1 }).first();
  await expect(heading).toBeVisible();
  const row = heading.locator("..");
  await expect(row).toHaveClass(/erp-page-title/);
  await expect(row.getByRole("button", { name: "Previous page", exact: true })).toHaveCount(0);
  await expect(row.getByRole("button", { name: "Next page", exact: true })).toHaveCount(0);
  await expect(page.locator(".erp-page-history-fallback:visible")).toHaveCount(
    0,
  );
}
async function checkTables() {
  const frames = active().locator(".erp-table-frame>.relative:visible");
  for (const frame of await frames.all()) {
    const geometry = await frame.evaluate((node) => ({
      client: node.clientHeight,
      scroll: node.scrollHeight,
      max: getComputedStyle(node).maxHeight,
      overflowY: getComputedStyle(node).overflowY,
    }));
    assert.equal(geometry.max, "none");
    assert.ok(
      geometry.scroll <= geometry.client + 1,
      "The table grows instead of scrolling vertically",
    );
    assert.equal(geometry.overflowY, "hidden");
  }
  for (const tabs of await active().getByRole("tablist").all())
    assert.equal(
      await tabs.evaluate((node) => getComputedStyle(node).overflowY),
      "hidden",
    );
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
    "No viewport overflow",
  );
}
try {
  const screens = [
    ["repository", "/records?page_size=25"],
    ["workspace", "/records/home"],
    ["registry", "/records/registry"],
    ["governance", "/records/governance"],
    ["configuration", "/records/configuration"],
    ["capture", "/records/capture"],
    ["integrations", "/records/integrations"],
    ["detail", `/records/${auth.document}`],
  ];
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 1440 ? 1000 : 844 });
    for (const [name, path] of screens) {
      await page.goto(base + path, { waitUntil: "domcontentloaded" });
      await checkHeading();
      await expect
        .poll(async () =>
          (await active().locator("tbody:visible").allTextContents()).every(
            (body) => !body.includes("Loading"),
          ),
        )
        .toBe(true);
      await checkTables();
      if (name === "detail" && width === 1440)
        await expect(page.locator('canvas[data-rendered-page="1"]:visible').first()).toBeVisible();
      await page.screenshot({
        path: `${dir}/${name}-${width}.png`,
        timeout: 15000,
      });
      console.log(
        `PASS ${name} ${width}: inline navigation, natural table height, no tab-strip vertical scroll`,
      );
      if (name === "registry" && width === 1440) {
        await page.getByRole("button",{name:"Scan document",exact:true}).click();
        await expect(page.getByRole("region", {name:"Scan document", exact:true})).toBeVisible();
        await expect(page.getByRole("dialog")).toHaveCount(0);
        await page.keyboard.press("Escape");
      }
      if (name === "repository") {
        await expect(
          page.getByText("EDRMS / Documents", { exact: true }),
        ).toHaveCount(0);
        await active().evaluate((node) => {
          node.scrollTop = 500;
        });
        assert.ok(
          await active().evaluate((node) => node.scrollTop > 100),
          "The main page scrolls",
        );
        for (const frame of await active()
          .locator(".erp-table-frame>.relative:visible")
          .all())
          assert.equal(await frame.evaluate((node) => node.scrollTop), 0);
        await active().evaluate((node) => {
          node.scrollTop = 0;
        });
      }
    }
  }
  // Returning from a document retains the original list context.
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base + "/records?q=Supplier&page_size=10", {
    waitUntil: "domcontentloaded",
  });
  await checkHeading();
  await page.locator(".records-repository-file a:visible").first().click();
  await checkHeading();
  await active()
    .getByRole("navigation", { name: "Document breadcrumb", exact: true }).getByRole("link")
    .click();
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", {name:"Next page", exact:true})).toHaveCount(0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: contextual return navigation and all compact EDRMS screens",
  );
} catch (error) {
  console.error(errors);
  await page
    .screenshot({ path: `${dir}/failure.png`, timeout: 15000 })
    .catch(() => {});
  throw error;
} finally {
  await browser.close();
}
