/** Synthetic UI checks; never contacts an authority or installs an update. */
import assert from "node:assert/strict";
import { chromium, expect as baseExpect } from "@playwright/test";
const base = process.env.UI_TEST_URL || "http://127.0.0.1:5195";
assert.ok(["127.0.0.1", "localhost"].includes(new URL(base).hostname));
const expect = baseExpect.configure({ timeout: 20000 });
const user = {
  id: 991,
  username: "update.test",
  is_superuser: false,
  is_staff: true,
  active_role: "tenant_admin",
  organization_id: 1,
  tenant_id: 1,
  organization_name: "Fixture",
  permissions: [],
  memberships: [],
};
const status = {
  installation: {
    profile: "edrms",
    modules: ["platform-core", "records"],
    authority: false,
    release: { id: "old-release", version: "5" },
  },
  configured: true,
  automatic_checks: true,
  checked_at: new Date().toISOString(),
  error: "",
  available: {
    release_id: "new-release",
    version: "6",
    notes: "Tested document fixes. Database migration and restart required.",
    bytes: 100,
    sha256: "a".repeat(64),
  },
  approved_release: null,
};
const browser = await chromium.launch({ channel: "chrome", headless: true });
let checks = 0,
  approvals = 0;
const errors = [];
try {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    acceptDownloads: true,
  });
  await context.addInitScript((user) => {
    localStorage.setItem("sl-erp-token", "synthetic-client-token");
    localStorage.setItem("sl-erp-user", JSON.stringify(user));
    localStorage.setItem("sl-erp-last-activity", String(Date.now()));
  }, user);
  await context.route("https://fonts.googleapis.com/**", (route) =>
    route.fulfill({ contentType: "text/css", body: "" }),
  );
  await context.route("**/api/**", async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname;
    let data = { results: [], count: 0, data: {} };
    if (path.endsWith("/auth/me/")) data = user;
    else if (path.includes("/workspace/navigation/"))
      data = {
        active_module_slugs: ["platform-core", "records"],
        sections: [],
      };
    else if (path.includes("/tenants/self/"))
      data = { id: 1, code: "fixture", name: "Fixture" };
    else if (path.includes("/settings/"))
      data = { workspace_name: "Fixture EDRMS" };
    else if (path.endsWith("/installation-updates/download/")) {
      assert.equal(request.method(), "POST");
      assert.deepEqual(request.postDataJSON(), { release_id: "new-release" });
      approvals++;
      status.approved_release = "new-release";
      return route.fulfill({
        contentType: "application/zip",
        body: Buffer.from("synthetic archive"),
      });
    } else if (path.endsWith("/installation-updates/")) {
      if (request.method() === "POST") checks++;
      data = status;
    }
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(data),
    });
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(base + "/platform/system-updates", {
    waitUntil: "domcontentloaded",
    timeout: 60000,
  });
  await expect(
    page.getByRole("heading", { name: "System updates", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Update available", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Installed version:", { exact: false }),
  ).toContainText("5");
  await expect(
    page.getByText(status.available.notes, { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Check for updates", exact: true })
    .click();
  await expect.poll(() => checks).toBe(1);
  await page
    .getByRole("button", { name: "Approve and download update", exact: true })
    .click();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  assert.equal(approvals, 0, "Cancel must never download or approve");
  await page
    .getByRole("button", { name: "Approve and download update", exact: true })
    .click();
  const downloaded = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Approve and download", exact: true })
    .click();
  assert.equal((await downloaded).suggestedFilename(), "product-update-6.zip");
  await expect.poll(() => approvals).toBe(1);
  await expect(
    page.getByText(/This update was approved for download/),
  ).toContainText("still 5");
  status.available = null;
  status.error =
    "Update checks are unavailable. Check authority connectivity and the annual licence.";
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.getByRole("alert")).toContainText(
    "Update checks are unavailable",
  );
  await expect(
    page.getByRole("button", {
      name: "Approve and download update",
      exact: true,
    }),
  ).toHaveCount(0);
  status.error = "";
  status.configured = false;
  status.installation.release = null;
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(
    page.getByRole("button", { name: "Check for updates", exact: true }),
  ).toBeDisabled();
  await expect(
    page.getByText(
      "Install a versioned package manually once to enable online update discovery.",
    ),
  ).toBeVisible();
  status.installation.authority = true;
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(
    page.getByText(/Publish client updates from Products/),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Check for updates", exact: true }),
  ).toHaveCount(0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: automatic-check status, client notice, manual check, explicit approval/cancel, verified-download handoff, unchanged installed version, unavailable authority and first-upgrade guidance.",
  );
} finally {
  await browser.close();
}
