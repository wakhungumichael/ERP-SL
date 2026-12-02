/** UI acceptance against an isolated database. Large-tree responses are fixtures;
 * real tree authorization and 10,000-node pagination are covered by Django tests. */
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
const dir = "output/edrms-ui-refactor/screenshots";
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1366, height: 768 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  auth.token,
);
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.setDefaultTimeout(30000);
const overflow = async () =>
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
    "Viewport overflow",
  );
const shot = async (name) => {
  console.log(`Checking ${name}`);
  await page.locator("h1:visible").first().evaluate((heading) => {
    for (
      let parent = heading.parentElement;
      parent;
      parent = parent.parentElement
    )
      parent.scrollTop = 0;
  });
  await expect
    .poll(() =>
      page
        .locator("tbody")
        .allTextContents()
        .then((rows) => rows.every((text) => !text.includes("Loading"))),
    )
    .toBe(true);
  await expect(
    page.getByText("Checking text recognition...", { exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByText("Checking scanner connections...", { exact: true }),
  ).toHaveCount(0);
  await overflow();
  await page.screenshot({
    path: `${dir}/${name}.png`,
    fullPage: true,
    timeout: 15000,
  });
  console.log(`Saved ${name}`);
};
try {
  await page.goto(`${base}/records?ordering=title&page_size=10`, { waitUntil: "domcontentloaded", timeout:60000 });
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("navigation", { name: "EDRMS areas" }),
  ).toHaveCount(0);
  await expect(page.locator("tbody tr:visible")).toHaveCount(10);
  const separator = page.getByRole("separator", { name: "Resize file plan" });
  await separator.focus();
  await page.keyboard.press("End");
  await expect(separator).toHaveAttribute("aria-valuenow", "380");
  await page.reload();
  await expect(separator).toHaveAttribute("aria-valuenow", "380");
  await separator.focus();
  await page.keyboard.press("Home");
  await expect(separator).toHaveAttribute("aria-valuenow", "200");
  await page
    .getByRole("textbox", { name: "Find file plan location" })
    .fill("Correspondence");
  await page.getByRole("button", { name: /Correspondence$/ }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("include_descendants"))
    .toBe("true");
  await page
    .getByRole("button", { name: "All documents", exact: true })
    .click();
  await page.getByRole("textbox", { name: "Find file plan location" }).fill("");
  await page.getByRole("button", { name: "Document name", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("ordering"))
    .toBe("-title");
  const returnUrl = page.url();
  await page
    .locator(".records-repository-file a")
    .first()
    .click();
  await expect(
    page.getByRole("tab", { name: "Details", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("navigation", { name: "Document breadcrumb", exact: true }).getByRole("link")
    .click();
  await expect(page).toHaveURL(returnUrl);
  await shot("01-repository");
  await page.getByRole("button", { name: "Add document", exact: true }).click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await expect(page.getByLabel(/^Title/)).toBeFocused();
  await shot("02-capture");
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.goto(`${base}/records/${auth.document}`);
  await expect(
    page.locator('canvas[data-rendered-page="1"]').first(),
  ).toBeVisible();
  const canvas = page.locator('canvas[data-rendered-page="1"]').first();
  const oldWidth = await canvas.evaluate((el) => el.width);
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  await expect
    .poll(() => canvas.evaluate((el) => el.width))
    .toBeGreaterThan(oldWidth);
  await page.getByRole("button", { name: "Rotate", exact: true }).click();
  await expect(canvas).toBeVisible();
  await shot("03-document-detail");
  for (const [path, title, name] of [
    ["/records/home", "My workspace", "04-workspace"],
    ["/records/registry", "Digital registry", "05-registry"],
    ["/records/governance", "Disposition & holds", "06-governance"],
    ["/records/configuration", "Configurations", "07-configuration"],
    ["/records/capture", "Scanner & OCR", "08-scanner-ocr"],
    ["/records/integrations", "Integrations", "09-integrations"],
  ]) {
    await page.goto(base + path);
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("navigation", { name: "EDRMS areas" }),
    ).toHaveCount(0);
    await shot(name);
  }
  await page.goto(`${base}/records/registry`);
  await expect(
    page.getByRole("heading", { name: "Digital registry", exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Incoming", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("direction"))
    .toBe("incoming");
  await page.getByRole("combobox", { name: "Correspondence status", exact: true }).click();
  await page.getByRole("option", { name: "Overdue", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("overdue"))
    .toBe("true");
  for (const [width, height] of [
    [1280, 720],
    [1920, 1080],
    [390, 844],
    [320, 740],
  ]) {
    await page.setViewportSize({ width, height });
    await page.goto(`${base}/records?page_size=10`);
    await expect(
      page.getByRole("heading", { name: "Documents", exact: true }),
    ).toBeVisible();
    await expect(page.locator("tbody tr:visible")).toHaveCount(10);
    await shot(`10-repository-${width}`);
    await page.goto(`${base}/records/capture?section=ocr`);
    await expect(
      page.getByRole("heading", { name: "Text recognition", exact: true }),
    ).toBeVisible();
    await shot(`11-capture-${width}`);
  }
  await page.setViewportSize({ width: 1366, height: 768 });
  const treeRequests = [];
  await page.route("**/api/records/file-plan/**", async (route) => {
    const url = new URL(route.request().url());
    treeRequests.push(url.search);
    const parent = url.searchParams.get("parent");
    const q = url.searchParams.get("q");
    const n = Number(url.searchParams.get("page")) || 1;
    const size = Number(url.searchParams.get("page_size")) || 25;
    const count = q ? 1 : parent ? 1 : 10000;
    const results = q
      ? [
          {
            id: 90000,
            name: "A very long authorized classification ".repeat(8),
            code: "LONG",
            parent: null,
            has_children: false,
          },
        ]
      : parent
        ? [
            {
              id: Number(parent) + 10000,
              name: "Deep nested classification ".repeat(12),
              code: "DEEP",
              parent: Number(parent),
              has_children: true,
            },
          ]
        : Array.from({ length: size }, (_, i) => ({
            id: (n - 1) * size + i + 1,
            name: `Location ${(n - 1) * size + i + 1}`,
            code: `F${i}`,
            parent: null,
            has_children: true,
          }));
    await route.fulfill({
      json: {
        count,
        next: !q && !parent && n * size < count ? "next" : null,
        previous: n > 1 ? "previous" : null,
        results,
      },
    });
  });
  await page.goto(`${base}/records?page_size=10`);
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  if (await page.getByRole("button", { name: "Expand file plan", exact: true }).count())
    await page.getByRole("button", { name: "Expand file plan", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Find file plan location" })
    .fill("long");
  await expect(
    page.getByRole("button", {
      name: /^A very long authorized classification/,
    }),
  ).toBeVisible();
  await overflow();
  await page.getByRole("textbox", { name: "Find file plan location" }).fill("");
  await expect(
    page.getByRole("button", { name: "Expand Location 1", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Expand Location 1", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: /^Deep nested classification/ }).first(),
  ).toBeVisible();
  for (let depth = 0; depth < 10; depth++) {
    const expand = page
      .getByRole("button", { name: /^Expand Deep nested classification/ })
      .first();
    await expand.click();
    await expect
      .poll(
        () =>
          treeRequests.filter(
            (q) => q.includes("parent=") && !q.includes("parent=&"),
          ).length,
      )
      .toBeGreaterThan(depth + 1);
  }
  await overflow();
  assert.ok(
    (await page.getByRole("treeitem").count()) <= await page.getByRole("tree").evaluate((tree) => Math.ceil(tree.clientHeight / 36) + 6),
    "Tree renders a bounded virtual window",
  );
  await page.getByRole("button", { name: "Next file plan page" }).click();
  await expect
    .poll(() => treeRequests.some((q) => q.includes("page=2")))
    .toBe(true);
  await shot("12-large-file-plan");
  assert.deepEqual(errors, []);
  console.log(
    "PASS: shared screens, removed duplicate navigation, server sorting/return state, keyboard resize/persistence, PDF controls, capture focus, direction/status filters, 320–1920px layouts, virtualized 10,000-location fixture and lazy child/paging requests.",
  );
} catch (error) {
  console.error(error);
  await page
    .screenshot({ path: `${dir}/failure.png`, fullPage: true, timeout: 15000 })
    .catch(() => {});
  console.log((await page.locator("body").innerText()).slice(-1800));
  console.log(errors);
  throw error;
} finally {
  await browser.close();
}
