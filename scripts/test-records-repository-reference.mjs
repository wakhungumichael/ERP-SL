/** Live repository controls and screenshot-only reference data; no production writes. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(
  readFileSync("output/edrms-ui-refactor/auth.json", "utf8"),
);
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1698, height: 1000 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  auth.token,
);
const page = await context.newPage();
page.setDefaultNavigationTimeout(60000);
const expect = baseExpect.configure({ timeout: 30000 });
const dir = "output/edrms-ui-refactor/screenshots/repository-reference";
mkdirSync(dir, { recursive: true });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const ready = async () => {
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  await expect
    .poll(() => page.locator("tbody:visible").innerText())
    .not.toContain("Loading");
};
try {
  await page.goto(base + "/records?q=EDMS-DEMO&page_size=10&ordering=title", {
    waitUntil: "domcontentloaded",
  });
  await ready();
  await expect(page.locator("tbody:visible tr")).toHaveCount(10);
  assert.deepEqual(
    await page
      .locator(".records-repository-tabs")
      .getByRole("tab")
      .allTextContents(),
    ["All documents", "My documents", "Drafts", "Official records", "Archived"],
  );
  await expect(
    page.getByPlaceholder("Search documents...", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByPlaceholder("Find folder...", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Modified", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("ordering"))
    .toBe("updated_at");
  const returnUrl = page.url();
  await page.locator(".records-repository-file a:visible").first().click();
  await expect(
    page.getByRole("tab", { name: "Details", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("navigation", { name: "Document breadcrumb", exact: true }).getByRole("link")
    .click();
  await expect(page).toHaveURL(returnUrl);
  await ready();
  await page.getByRole("button", { name: "Choose displayed columns" }).click();
  await page
    .getByRole("menuitemcheckbox", { name: "Reference", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toHaveCount(0);
  await page.reload({ waitUntil: "domcontentloaded" });
  await ready();
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Choose displayed columns" }).click();
  await page
    .getByRole("menuitemcheckbox", { name: "Reference", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("columnheader", { name: "Reference", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "Approval", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Choose displayed columns" }).click();
  await expect(
    page.getByRole("menuitemcheckbox", { name: "Approval", exact: true }),
  ).toHaveAttribute("aria-checked", "false");
  await page
    .getByRole("menuitemcheckbox", { name: "Approval", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("columnheader", { name: "Approval", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Choose displayed columns" }).click();
  await page
    .getByRole("menuitemcheckbox", { name: "Approval", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await page
    .getByRole("checkbox", { name: /^Select row / })
    .first()
    .click();
  await expect(
    page.getByRole("button", { name: /Export \(1\)/ }),
  ).toBeVisible();
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: /Export \(1\)/ }).click();
  const download = await downloading;
  const csv = readFileSync(await download.path(), "utf8");
  assert.equal(
    csv.trim().split("\r\n").length,
    2,
    "Only selected visible row exported",
  );
  await page.getByRole("tab", { name: "My documents", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("mine"))
    .toBe("true");
  assert.equal(new URL(page.url()).searchParams.get("record_status"), null);
  await page
    .getByRole("tab", { name: "Official records", exact: true })
    .click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("record_status"))
    .toBe("record");
  await expect(page.getByRole("button", { name: /Export \(1\)/ })).toHaveCount(
    0,
  );
  await page.getByRole("tab", { name: "All documents", exact: true }).click();
  await ready();
  await page.getByRole("button", { name: "Filters", exact: true }).click();
  await expect(
    page.getByText("Document filters", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("combobox", { name: "Record status", exact: true }),
  ).toBeVisible();
  const folderChoices = page.waitForResponse(
    (response) =>
      response.url().includes("/api/records/file-plan/") &&
      new URL(response.url()).searchParams.get("q") === "Correspondence",
  );
  await page
    .getByRole("combobox", { name: "File plan location", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Search file plan location", exact: true })
    .fill("Correspondence");
  assert.equal((await folderChoices).status(), 200);
  const folderOption = page
    .getByRole("option")
    .filter({ hasText: "Correspondence" })
    .first();
  await expect(folderOption).toBeVisible();
  await folderOption.click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("classification"))
    .not.toBeNull();
  await page.keyboard.press("Escape");
  await page
    .getByRole("button", { name: "All documents", exact: true })
    .click();
  await page.getByRole("button", { name: "Saved views", exact: true }).click();
  await page
    .getByRole("button", { name: "Save current view", exact: true })
    .click();
  await expect(
    page.getByRole("region", { name: "Save current search" }),
  ).toBeVisible();
  await page
    .locator("[data-workspace-record-page]:visible")
    .getByRole("button", { name: "Cancel", exact: true })
    .click();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Add document", exact: true }).click();
  await expect(page.getByLabel(/^Title/)).toBeFocused();
  await page
    .locator("[data-workspace-record-page]:visible")
    .getByRole("button", { name: "Cancel", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Scan document", exact: true })
    .click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await page
    .getByRole("button", { name: /^More actions / })
    .first()
    .click();
  await page
    .getByRole("menuitem", { name: "Quick preview", exact: true })
    .click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Collapse file plan" }).click();
  await expect(
    page.getByRole("complementary", { name: "File plan explorer" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Expand file plan" }).click();
  const resize = page.getByRole("separator", { name: "Resize file plan" });
  await resize.focus();
  await page.keyboard.press("End");
  await expect(resize).toHaveAttribute("aria-valuenow", "380");
  await page.keyboard.press("Home");
  await expect(resize).toHaveAttribute("aria-valuenow", "200");
  await page.screenshot({ path: `${dir}/live-repository.png`, timeout: 15000 });
  console.log(
    "PASS: live filtering, sorting, return context, columns, selected export, capture, inspector and explorer",
  );

  // Visual comparison fixtures never enter the database.
  const names = [
    "Imprest application",
    "Travel authorization",
    "Payment confirmation",
    "Imprest surrender",
    "Supporting receipts",
  ];
  const statuses = ["registered", "draft", "record", "registered", "record"];
  const docs = names.map((title, i) => ({
    id: 91000 + i,
    title,
    reference: `KSB/IMP/00${i + 1}`,
    current_file_name: `${title}.pdf`,
    current_version: 1,
    workflow_status: "draft",
    confidentiality: "internal",
    department: "Finance",
    data_class_name: "Correspondence",
    legal_hold: false,
    record_status: statuses[i],
    updated_at: `2026-11-${i < 2 ? "26" : "25"}T08:00:00+03:00`,
  }));
  await page.route("**/api/records/documents/?*", async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const size = Number(params.get("page_size") || 25),
      current = Number(params.get("page") || 1);
    await route.fulfill({
      json: {
        count: 1248,
        results:
          current === 1
            ? docs
            : docs.map((d) => ({
                ...d,
                id: d.id + 10,
                title: d.title + " page 2",
              })),
        summary: {},
        facets: {},
      },
    });
  });
  const folders = [
    { id: 92001, name: "Administration", parent: null, has_children: false },
    { id: 92002, name: "Finance", parent: null, has_children: true },
    { id: 92005, name: "Procurement", parent: null, has_children: false },
    { id: 92006, name: "Human resources", parent: null, has_children: false },
    { id: 92007, name: "Legal affairs", parent: null, has_children: false },
  ];
  await page.route("**/api/records/file-plan/?*", async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const results = params.has("selected")
      ? [
          {
            id: 92003,
            name: "Imprest records",
            parent: 92002,
            has_children: false,
          },
        ]
      : params.get("parent") === "92002"
        ? [
            {
              id: 92003,
              name: "Imprest records",
              parent: 92002,
              has_children: false,
            },
            {
              id: 92004,
              name: "Payment vouchers",
              parent: 92002,
              has_children: false,
            },
          ]
        : folders;
    await route.fulfill({
      json: {
        count: results.length,
        results,
        next: null,
        path: [
          { id: 92002, name: "Finance" },
          { id: 92003, name: "Imprest records" },
        ],
      },
    });
  });
  await page.evaluate(() => {
    Object.keys(localStorage)
      .filter((key) => key.startsWith("records-file-plan:"))
      .forEach((key) =>
        localStorage.setItem(
          key,
          JSON.stringify({ width: 260, expanded: ["92002"] }),
        ),
      );
  });
  await page.goto(
    base +
      "/records?classification=92003&include_descendants=true&page_size=25",
    { waitUntil: "domcontentloaded" },
  );
  await ready();
  await expect(page.locator(".records-repository-path:visible")).toHaveText(
    "Finance / Imprest records",
  );
  await expect(page.locator("tbody:visible tr")).toHaveCount(5);
  for (const width of [1698, 1366, 768, 390, 320]) {
    await page.setViewportSize({ width, height: width > 1000 ? 1000 : 844 });
    await page
      .getByRole("heading", { name: "Documents", exact: true })
      .evaluate((el) => {
        for (let p = el.parentElement; p; p = p.parentElement) p.scrollTop = 0;
      });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
      `overflow at ${width}`,
    );
    await page.screenshot({
      path: `${dir}/repository-${width}.png`,
      timeout: 15000,
    });
    console.log(`Rendered repository at ${width}`);
    if (width === 1698)
      await page
        .locator(".records-repository:visible")
        .screenshot({ path: `${dir}/reference-surface.png`, timeout: 15000 });
  }
  await page.setViewportSize({ width: 1698, height: 1000 });
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("page"))
    .toBe("2");
  await expect(
    page.getByText("Showing 26–50 of 1,248 documents", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "Rows per page", exact: true })
    .click();
  await page.getByRole("option", { name: "50", exact: true }).click();
  await expect
    .poll(() => new URL(page.url()).searchParams.get("page_size"))
    .toBe("50");
  await expect
    .poll(() => new URL(page.url()).searchParams.get("page"))
    .toBe("1");
  assert.deepEqual(errors, []);
  console.log(
    "PASS: reference layout, responsive bounds and server pagination",
  );
} catch (error) {
  if (errors.length) console.error("Browser errors:", errors);
  await page
    .screenshot({ path: `${dir}/failure.png`, timeout: 15000 })
    .catch(() => {});
  throw error;
} finally {
  await browser.close();
}
