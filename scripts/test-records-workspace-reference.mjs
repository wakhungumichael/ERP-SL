/** Workspace layout and interactions; live reads use an isolated acceptance DB. */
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
  viewport: { width: 1920, height: 1080 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  auth.token,
);
const page = await context.newPage();
page.setDefaultNavigationTimeout(60000);
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const dir = "output/edrms-ui-refactor/screenshots/workspace-reference";
mkdirSync(dir, { recursive: true });
const reference = {
  today: "2026-11-26",
  counts: { drafts: 12, assigned: 8, approvals: 5, overdue: 3 },
  attention_count: 4,
  attention: [
    {
      id: 1,
      title: "Incoming inspection request",
      subtitle: "Registry assignment",
      date: "2026-11-26",
      overdue: false,
      href: `/records/${auth.document}`,
    },
    {
      id: 2,
      title: "Departmental expenditure report",
      subtitle: "Approval",
      date: "2026-11-26",
      overdue: false,
      href: "/workflows/approvals",
    },
    {
      id: 3,
      title: "Imprest surrender",
      subtitle: "Follow-up",
      date: "2026-11-25",
      overdue: true,
      href: "/records/registry?overdue=true",
    },
    {
      id: 4,
      title: "Board correspondence",
      subtitle: "Complete metadata",
      date: "2026-11-28",
      overdue: false,
      href: `/records/${auth.document}`,
    },
  ],
  recent: [
    { id: auth.document, title: "Board meeting minutes" },
    { id: auth.document + 1, title: "Procurement report" },
  ],
};
try {
  const response = await context.request.get(base + "/api/records/workspace/", {
    headers: { Authorization: `Token ${auth.token}` },
  });
  assert.equal(response.status(), 200, await response.text());
  const live = await response.json();
  await page.goto(base + "/records/home", { waitUntil: "domcontentloaded" });
  await expect(
    page.getByRole("heading", { name: "My workspace", exact: true }),
  ).toBeVisible();
  await expect(
    page.locator(".records-home-metric").first().locator("strong"),
  ).toHaveText(String(live.counts.drafts));
  await page.screenshot({ path: `${dir}/live-workspace.png`, timeout: 15000 });
  await page.getByRole("link", { name: /Upload document/ }).click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.goto(base + `/records/${auth.document}`, {
    waitUntil: "domcontentloaded",
  });
  await expect(
    page.getByRole("tab", { name: "Details", exact: true }),
  ).toBeVisible();
  await page.goto(base + "/records/home", { waitUntil: "domcontentloaded" });
  await expect(page.locator(".records-home-recent li").first()).toContainText(
    "Supplier service agreement",
  );
  await page.getByRole("button", { name: "View history", exact: true }).click();
  await expect(
    page.getByRole("heading", {
      name: "Recently viewed documents",
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Close history", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Scan document", exact: true })
    .click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await page.keyboard.press("Escape");
  // Reference-only responses reproduce the supplied illustrative content.
  // These are never written to the application database.
  await page.route("**/api/records/workspace/**", (route) =>
    route.fulfill({ json: reference }),
  );
  for (const [width, height] of [
    [1920, 1080],
    [1366, 900],
    [768, 1024],
    [390, 844],
    [320, 740],
  ]) {
    await page.setViewportSize({ width, height });
    await page.goto(base + "/records/home", { waitUntil: "domcontentloaded" });
    await expect(
      page.getByRole("heading", { name: "Requires my attention", exact: true }),
    ).toBeVisible();
    await expect(page.locator(".records-home-task-list li")).toHaveCount(4);
    await expect(page.locator(".records-home-overdue strong")).toHaveText("3");
    await expect(page.locator(".records-home-heading time")).toHaveText(
      "26 November 2026",
    );
    await expect(page.locator(".records-home tbody")).toHaveCount(0);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
      `Overflow at ${width}`,
    );
    await page.screenshot({
      path: `${dir}/workspace-${width}.png`,
      timeout: 15000,
    });
    if (width === 1920)
      await page
        .locator(".records-home")
        .screenshot({ path: `${dir}/reference-surface.png`, timeout: 15000 });
  }
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.route("**/api/records/workspace/**", route => {
    const params = new URL(route.request().url()).searchParams;
    const pageNumber = Number(params.get("page")) || 1;
    const pageSize = Number(params.get("page_size")) || 4;
    const tasks = Array.from({length:30}, (_,index) => ({...reference.attention[index % 4], id: index+1}));
    return route.fulfill({json:{...reference,attention_count:30,attention:tasks.slice((pageNumber-1)*pageSize,pageNumber*pageSize)}});
  });
  await page.getByRole("button", { name: "View all", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "View less", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".records-home-task-list li")).toHaveCount(25);
  await page.getByRole("button", {name:"Next",exact:true}).click();
  await expect(page.locator(".records-home-task-list li")).toHaveCount(5);
  await page.getByRole("combobox", {name:"Rows per page",exact:true}).click();
  await page.getByRole("option",{name:"10 per page",exact:true}).click();
  await expect(page.locator(".records-home-task-list li")).toHaveCount(10);
  await page.getByRole("link", { name: /Register correspondence/ }).click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  assert.deepEqual(errors, []);
  console.log(
    "PASS: live counts, real recent history, upload/scanner/correspondence actions, reference composition, expansion and 320–1920px layouts. Reference numbers are browser fixtures only.",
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
