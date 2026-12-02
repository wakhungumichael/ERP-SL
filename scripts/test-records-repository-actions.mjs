/** Real capture launchers plus paginated tree fixtures; no production writes. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5181";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync("output/edrms-ui-refactor/auth.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({ viewport: { width: 1698, height: 1100 } });
await context.addInitScript((token) => localStorage.setItem("sl-erp-token", token), auth.token);
await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
const page = await context.newPage();
const expect = baseExpect.configure({ timeout: 30000 });
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const dir = "output/edrms-ui-refactor/screenshots/repository-actions";
mkdirSync(dir, { recursive: true });
const button = (name) => page.getByRole("button", { name, exact: true });
const ready = async () => {
  await expect(page.getByRole("heading", { name: "Documents", exact: true })).toBeVisible();
  await expect.poll(() => page.locator("tbody:visible").innerText()).not.toContain("Loading");
};
try {
  await page.goto(`${base}/records?page_size=10`, { waitUntil: "domcontentloaded", timeout: 60000 });
  await ready();
  const heading = await page.getByRole("heading", { name: "Documents", exact: true }).boundingBox();
  for (const name of ["Scan document", "Add multiple documents", "Add document"]) {
    const action = button(name);
    await expect(action).toBeVisible();
    const box = await action.boundingBox();
    assert.ok(Math.abs(box.y + box.height / 2 - heading.y - heading.height / 2) < 8, `${name} aligns with Documents`);
    await action.click();
    await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Documents", exact: true })).toBeHidden();
    await expect(button("Next page")).toHaveCount(0);
    await button("Back").click();
    await expect(page.locator("[data-workspace-record-page]:visible")).toHaveCount(0);
  }
  for (const name of ["More repository actions", "File plan", "My work"])
    await expect(button(name)).toHaveCount(0);
  const utilities = page.locator(".records-repository-utilities:visible");
  assert.deepEqual(await utilities.getByRole("button").allTextContents().then((names) => names.map((name) => name.trim())), ["Save search", "\u2193 Export", "", ""]);
  await button("Save search").click();
  await expect(page.getByRole("region", { name: "Save current search" })).toBeVisible();
  await page.locator("[data-workspace-record-page]:visible").getByRole("button", { name: "Cancel", exact: true }).click();
  const refresh = page.waitForResponse((response) => response.url().includes("/api/records/documents/?"));
  await button("Refresh records").click();
  assert.equal((await refresh).status(), 200);
  await button("Print displayed rows").click();
  await expect(page.frameLocator("iframe").getByRole("table")).toBeAttached();
  await page.screenshot({ path: `${dir}/live-desktop.png`, timeout: 15000 });

  const requests = [];
  await page.route("**/api/records/file-plan/**", async (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.has("selected")) return route.continue();
    const parent = params.get("parent") || "";
    const q = params.get("q") || "";
    const pageNumber = Number(params.get("page")) || 1;
    const size = Number(params.get("page_size")) || 25;
    requests.push({ parent, q, page: pageNumber, size });
    const count = q ? 60 : parent ? 205 : 10000;
    const offset = (pageNumber - 1) * size;
    await route.fulfill({ json: {
      count, next: offset + size < count ? "next" : null,
      results: Array.from({ length: Math.max(0, Math.min(size, count - offset)) }, (_, i) => ({
        id: (parent ? 100000 : q ? 200000 : 0) + offset + i + 1,
        name: `${parent ? "Child" : q ? "Needle" : "Folder"} ${offset + i + 1}`,
        code: `F${offset + i + 1}`, parent: parent ? Number(parent) : null,
        has_children: !parent && !q && offset + i === 0,
      })),
    }});
  });
  await page.reload({ waitUntil: "domcontentloaded" });
  await ready();
  const pagination = page.getByRole("navigation", { name: "File plan pagination" });
  await expect(pagination).toContainText("Page 1 of 400");
  await expect(button("Previous file plan page")).toBeDisabled();
  await button("Next file plan page").click();
  await expect(pagination).toContainText("Page 2 of 400");
  await expect(button("Folder 26")).toBeVisible();
  await expect(button("Folder 1")).toHaveCount(0);
  await button("Previous file plan page").click();
  await expect(button("Expand Folder 1")).toBeVisible();
  await button("Expand Folder 1").click();
  await expect(button("Child 1")).toBeVisible();
  assert.ok(requests.some((r) => r.parent === "1" && r.size === 100));
  assert.ok(await page.getByRole("treeitem").count() <= await page.getByRole("tree").evaluate((tree) => Math.ceil(tree.clientHeight / 36) + 6));
  await page.getByRole("tree", { name: "File plan locations" }).evaluate((tree) => { tree.scrollTop = 3600; });
  await button("Load more locations").click();
  await expect.poll(() => requests.some((r) => r.parent === "1" && r.page === 2)).toBe(true);
  await page.getByRole("combobox", { name: "File plan folders per page" }).click();
  await page.getByRole("option", { name: "50 / page", exact: true }).click();
  await expect(pagination).toContainText("Page 1 of 200");
  await button("Next file plan page").click();
  await expect(button("Folder 51")).toBeVisible();
  await page.getByRole("textbox", { name: "Find file plan location" }).fill("needle");
  await expect(pagination).toContainText("Page 1 of 2");
  await expect(button("Needle 1")).toBeVisible();
  await button("Next file plan page").click();
  await expect(button("Needle 51")).toBeVisible();
  await expect(button("Next file plan page")).toBeDisabled();
  await button("Previous file plan page").click();
  await expect(button("Needle 1")).toBeVisible();
  await page.getByRole("textbox", { name: "Find file plan location" }).fill("");
  await expect(pagination).toContainText("Page 1 of 200");
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("combobox", { name: "File plan folders per page" })).toHaveValue("50");
  for (const width of [1698, 1366, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 1100 });
    await ready();
    for (const name of ["Scan document", "Add multiple documents", "Add document", "Save search", "Refresh records", "Print displayed rows"])
      await expect(button(name)).toBeVisible();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `${width}px viewport overflow`);
    assert.ok(await pagination.evaluate((nav) => nav.scrollWidth <= nav.clientWidth + 1), `${width}px pagination overflow`);
    assert.ok(await utilities.getByRole("button").evaluateAll((buttons) => {
      const centers = buttons.map((button) => { const box = button.getBoundingClientRect(); return box.y + box.height / 2; });
      return Math.max(...centers) - Math.min(...centers) < 2;
    }), `${width}px utility actions stay aligned`);
    await page.locator("[data-workspace-scroll]:visible").evaluate((main) => { main.scrollTop = 0; });
    await page.screenshot({ path: `${dir}/paginated-${width}.png`, timeout: 15000 });
  }
  // Folder content cannot determine the desktop panel height. Match empty,
  // short and long document pages, and remeasure after an async list refresh.
  await page.setViewportSize({ width: 1366, height: 1000 });
  const source = await context.request.get(`${base}/api/records/documents/?page_size=1`, {
    headers: { Authorization: `Token ${auth.token}` },
  }).then((response) => response.json());
  let documentRows = 0;
  await page.route("**/api/records/documents/?*", (route) => route.fulfill({ json: {
    ...source, count: documentRows,
    results: Array.from({ length: documentRows }, (_, index) => ({ ...source.results[0], id: 800000 + index, title: `Height check document ${index + 1}` })),
  }}));
  for (const count of [0, 5, 25, 100, 5]) {
    documentRows = count;
    const response = page.waitForResponse((response) => response.url().includes("/api/records/documents/?"));
    await button("Refresh records").click();
    await response;
    await expect.poll(() => page.locator(".records-repository-file a:visible").count()).toBe(count);
    await expect.poll(() => page.locator(".records-repository-grid:visible").evaluate((grid) => {
      const plan = grid.querySelector(".records-file-plan").getBoundingClientRect();
      const results = grid.querySelector(".records-repository-results").getBoundingClientRect();
      return Math.max(Math.abs(plan.top - results.top), Math.abs(plan.bottom - results.bottom));
    })).toBeLessThan(2);
    assert.ok(await page.getByRole("treeitem").count() <= await page.getByRole("tree").evaluate((tree) => Math.ceil(tree.clientHeight / 36) + 6));
    if (count === 25) {
      await page.locator("[data-workspace-scroll]:visible").evaluate((main) => { main.scrollTop = main.scrollHeight; });
      await page.screenshot({ path: `${dir}/height-25-bottom.png`, timeout: 15000 });
    }
  }
  assert.deepEqual(errors, []);
  console.log("PASS: visible aligned capture actions, dialogs, save search, refresh/print, root/search paging, persistent page size, lazy child paging, 10,000-folder virtualization, 320-1698px layouts and matching panel height for 0/5/25/100 rows.");
} catch (error) {
  await page.screenshot({ path: `${dir}/failure.png`, timeout: 15000 }).catch(() => {});
  throw error;
} finally {
  await browser.close();
}
