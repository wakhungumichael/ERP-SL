/** UI acceptance uses a disposable local organization and private test token. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";

const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5177";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const fixture = JSON.parse(
  readFileSync(
    process.env.RECORDS_TEST_AUTH || "output/records-acceptance/auth.json",
    "utf8",
  ),
);
const dir = "output/edrms-redesign/screenshots";
mkdirSync(dir, { recursive: true });
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  fixture.token,
);
const page = await context.newPage();
const errors = [];
page.setDefaultTimeout(20000);
const expect = baseExpect.configure({ timeout: 30000 });
page.on("pageerror", (e) => errors.push(e.message));
async function shot(name) {
  await page.screenshot({ path: `${dir}/${name}.png`, fullPage: true });
}
async function noOverflow() {
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
    "Page exceeds viewport",
  );
}
try {
  await page.goto(`${base}/records/home`);
  await expect(
    page.getByRole("heading", { name: "My workspace", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("navigation", { name: "EDRMS areas" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Requires my attention", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: /^My drafts/ }),
  ).not.toContainText("?");
  await shot("01-workspace");
  await page.goto(`${base}/records?q=EDMS-DEMO&page_size=10`);
  await expect(page.locator("tbody tr:visible")).toHaveCount(10);
  const toolbar = page.locator(".records-repository-toolbar:visible");
  assert.notEqual(
    await toolbar.evaluate((el) => getComputedStyle(el).backgroundColor),
    "rgb(234, 88, 12)",
  );
  await expect(
    page.getByRole("complementary", { name: "File plan explorer" }),
  ).toBeVisible();
  await page
    .getByRole("textbox", { name: "Find file plan location" })
    .fill("Correspondence");
  await expect(
    page.getByRole("button", { name: /Correspondence$/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: /Correspondence$/ }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("include_descendants"))
    .toBe("true");
  await page
    .getByRole("button", { name: "All documents", exact: true })
    .click();
  await expect(page.locator("tbody tr:visible")).toHaveCount(10);
  await page.getByRole("textbox", { name: "Find file plan location" }).fill("");
  await noOverflow();
  await shot("02-repository");
  await page
    .getByRole("button", { name: "More actions EDMS-DEMO-001", exact: true })
    .click();
  await page.getByRole("menuitem", { name: "Quick preview", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Quick inspector", exact: true }),
  ).toBeVisible();
  await expect(
    page.locator('[data-workspace-record-page] canvas[data-rendered-page="1"]'),
  ).toBeVisible();
  await shot("03-inspector");
  await page
    .locator("[data-workspace-record-page]:visible")
    .getByRole("button", { name: "Back", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Quick inspector", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Add document", exact: true }).click();
  const upload = page.locator("[data-workspace-record-page]:visible").locator('input[name="file"]');
  await upload.setInputFiles({
    name: "preview-letter.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(
      "Incoming correspondence\nReference: REVIEW-2026\nThis local preview has not been saved.",
    ),
  });
  await expect(
    page
      .locator("[data-workspace-record-page]:visible")
      .getByText("This local preview has not been saved.", { exact: false }),
  ).toBeVisible();
  await shot("04-capture");
  page.once("dialog", (d) => d.accept());
  await page
    .locator("[data-workspace-record-page]:visible")
    .getByRole("button", { name: "Cancel", exact: true })
    .click();
  await page.goto(`${base}/records/registry?overdue=true`);
  await expect(
    page.getByRole("heading", { name: "Digital registry", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("combobox", { name: "Correspondence status", exact: true }),
  ).toHaveValue("overdue");
  await shot("05-registry");
  await page.goto(`${base}/records/governance?queue=holds`);
  await expect(
    page.getByRole("tab", { name: "Active legal holds", exact: true }),
  ).toHaveAttribute("data-state", "active");
  await expect(
    page.getByText("EDMS-DEMO-010", { exact: false }).first(),
  ).toBeVisible();
  await shot("06-governance");
  await page
    .getByRole("tab", { name: "Awaiting second officer", exact: true })
    .click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("queue"))
    .toBe("pending");
  await page.goto(`${base}/records/configuration`);
  await expect(
    page.getByRole("heading", { name: "Configurations", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: /Data classes/ }).click();
  await expect(
    page.getByRole("combobox", { name: /Default retention for/ }).first(),
  ).toBeVisible();
  await shot("07-configuration");
  const response = await context.request.get(
    `${base}/api/records/documents/?q=EDMS-DEMO-001`,
    { headers: { Authorization: `Token ${fixture.token}` } },
  );
  const record = (await response.json()).results[0];
  await page.goto(`${base}/records/${record.id}`);
  await expect(
    page.getByRole("tab", { name: "Details", exact: true }),
  ).toBeVisible();
  await expect(
    page.locator('canvas[data-rendered-page="1"]').first(),
  ).toBeVisible();
  await shot("08-document-viewer");
  await page.goto(`${base}/workflows/approvals`);
  await expect(
    page
      .getByRole("heading", { name: "Workflow Requests", exact: true })
      .first(),
  ).toBeVisible();
  await shot("09-approvals");
  for (const width of [768, 390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(`${base}/records?q=EDMS-DEMO`);
    await expect(
      page.getByRole("heading", { name: "Documents", exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", {
        name: "More actions EDMS-DEMO-001",
        exact: true,
      }),
    ).toBeVisible();
    await noOverflow();
    await shot(`repository-${width}`);
    await page
      .getByRole("button", { name: "More actions EDMS-DEMO-001", exact: true })
      .click();
    await page.getByRole("menuitem", { name: "Quick preview", exact: true }).click();
    await expect(
      page.locator('[data-workspace-record-page] canvas[data-rendered-page="1"]'),
    ).toBeVisible();
    const box = await page.locator("[data-workspace-record-page]:visible").boundingBox();
    assert.ok(box && box.x >= -1 && box.x + box.width <= width + 1);
    await shot(`inspector-${width}`);
    await page.keyboard.press("Escape");
  }
  assert.deepEqual(errors, []);
  console.log(
    "PASS: all EDRMS areas, file-plan search/subtree, authenticated inspector, split capture, retention defaults, governance queues and three responsive sizes; screenshots saved.",
  );
} catch (error) {
  console.error(error);
  console.log(
    "Page",
    page.url(),
    (await page.locator("body").innerText()).slice(0, 3500),
    "Runtime errors",
    errors,
  );
  await shot("failure");
  throw error;
} finally {
  await browser.close();
}
