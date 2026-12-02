/** Final screen and column-preference checks against disposable local data. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(
  readFileSync(
    process.env.RECORDS_TEST_AUTH || "output/edrms-ui-refactor/auth.json",
    "utf8",
  ),
);
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1920, height: 1080 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  auth.token,
);
const page = await context.newPage();
page.setDefaultTimeout(30000);
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const dir = "output/edrms-ui-refactor/screenshots/final";
mkdirSync(dir, { recursive: true });
const screens = [
  ["repository", "/records?page_size=10", "Documents"],
  ["workspace", "/records/home", "My workspace"],
  ["registry", "/records/registry", "Digital registry"],
  ["governance", "/records/governance", "Disposition & holds"],
  ["configuration", "/records/configuration", "Configurations"],
  [
    "file-plan-administration",
    "/records/configuration?kind=classifications",
    "File plan management",
  ],
  ["scanner-ocr", "/records/capture?section=ocr", "OCR settings"],
  ["integrations", "/records/integrations", "Integrations"],
  [
    "document",
    `/records/${auth.document}`,
    "[DEMO] Supplier service agreement",
  ],
];
try {
  for (const width of [1920, 390]) {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : 844 });
    for (const [name, path, title] of screens.filter(
      ([name]) =>
        !process.env.RECORDS_VISUAL_ONLY ||
        name === process.env.RECORDS_VISUAL_ONLY,
    )) {
      await page.goto(base + path);
      const heading = page.getByRole("heading", { name: title, exact: true });
      await expect(heading).toBeVisible();
      await expect
        .poll(() =>
          page
            .locator("tbody:visible")
            .allTextContents()
            .then((rows) => rows.every((t) => !t.includes("Loading"))),
        )
        .toBe(true);
      if (name === "document") {
        const summary = page
          .locator("summary:visible")
          .filter({ hasText: "Current file" });
        if (!(await summary.evaluate((el) => el.closest("details").open)))
          await summary.click();
        await expect(
          page.locator('canvas[data-rendered-page="1"]:visible'),
        ).toBeVisible();
      }
      if (name === "scanner-ocr")
        await expect(
          page.getByText(
            "Text recognition tools are available on this server",
            { exact: true },
          ),
        ).toBeVisible();
      await heading.evaluate((el) => {
        for (let p = el.parentElement; p; p = p.parentElement) p.scrollTop = 0;
      });
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
        `${name} overflow at ${width}`,
      );
      await page.screenshot({
        path: `${dir}/${name}-${width}.png`,
        timeout: 15000,
      });
      console.log(`Rendered ${name} at ${width}`);
    }
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(base + "/records?page_size=10");
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  console.log(await page.locator("thead:visible").first().ariaSnapshot());
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Choose displayed columns", exact: true })
    .click();
  await page
    .getByRole("menuitemcheckbox", { name: "Reference", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toHaveCount(0);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toHaveCount(0);
  await page
    .getByRole("button", { name: "Choose displayed columns", exact: true })
    .click();
  await expect(
    page.getByRole("menuitemcheckbox", { name: "Reference", exact: true }),
  ).toHaveAttribute("aria-checked", "false");
  await page
    .getByRole("menuitemcheckbox", { name: "Reference", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toBeVisible();
  assert.deepEqual(errors, []);
  console.log(
    "PASS: selected screens rendered at desktop/phone sizes, no viewport overflow and persistent column preferences.",
  );
} catch (error) {
  console.error(error);
  await page
    .screenshot({ path: `${dir}/failure.png`, timeout: 15000 })
    .catch(() => {});
  throw error;
} finally {
  await browser.close();
}
