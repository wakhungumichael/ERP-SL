/** Synthetic local UI checks: no real builds, licences, clients or payments. */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";

const base = process.env.UI_TEST_URL || "http://127.0.0.1:5183";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const expect = baseExpect.configure({ timeout: 20000 });
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const out = "output/product-admin-review";
mkdirSync(out, { recursive: true });
const product = {
  id: 1,
  code: "edrms",
  name: "Client EDRMS",
  modules: ["records"],
  auto_issue: false,
  renewal_mode: "manual",
  validation_mode: "online",
  offline_grace_days: 3,
  resolved: {
    modules: ["platform-core", "records"],
    ready: true,
    profile: "edrms",
    reason: "",
  },
};
const admin = {
  id: 999,
  username: "saas.test",
  is_superuser: true,
  is_staff: true,
  active_role: "superadmin",
  organization_id: 1,
  tenant_id: 1,
  organization_code: "fixture",
  organization_name: "Fixture",
  permissions: [],
  memberships: [],
};
const entitlement = {
  id: 1,
  product_name: "Client EDRMS",
  tenant_name: "Fixture client",
  deployment_id: "11111111-1111-4111-8111-111111111111",
  expiry_date: "2027-12-02T10:00:00Z",
  license_status: "active",
  validation_mode: "online",
  renewal_mode: "manual",
  reported_version: "1.0.0",
  last_update_check_at: "2026-12-02T10:00:00Z",
};
const writes = [],
  errors = [];
let productFailure = null;
let builder = {
  enabled: false,
  clean: false,
  revision: "a".repeat(40),
  signing_ready: false,
};
let buildFailure = false;
let catalogDelay = 0;
let extraProducts = [];
let licenceIssued = false;
let publishedAt = null;
const unscopedTenantRequests = [];
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    ignoreHTTPSErrors: true,
  });
  await context.addInitScript((user) => {
    localStorage.setItem("sl-erp-token", "synthetic-saas-token");
    localStorage.setItem("sl-erp-user", JSON.stringify(user));
    localStorage.setItem("sl-erp-last-activity", String(Date.now()));
  }, admin);
  await context.route("https://fonts.googleapis.com/**", (route) =>
    route.fulfill({ contentType: "text/css", body: "" }),
  );
  await context.route("**/api/**", async (route) => {
    const request = route.request(),
      url = new URL(request.url()),
      path = url.pathname,
      method = request.method();
    let data = { results: [], count: 0, data: {} };
    if (path.endsWith("/auth/me/")) data = admin;
    else if (path.includes("/workspace/navigation/"))
      data = {
        active_module_slugs: ["platform-core", "records"],
        sections: [],
      };
    else if (path.includes("/tenants/self/")) {
      if (!url.searchParams.get("tenant_id")) {
        unscopedTenantRequests.push(path);
        return route.fulfill({
          status: 400,
          contentType: "application/json",
          body: JSON.stringify({
            detail:
              "Platform superadmins must supply ?tenant_id= to use this endpoint.",
          }),
        });
      }
      data = { id: 1, name: "Fixture", code: "fixture" };
    } else if (path.includes("/settings/"))
      data = { workspace_name: "Fixture ERP" };
    else if (path.endsWith("/product-catalog/")) {
      if (method === "POST") {
        const modules = request.postDataJSON().modules;
        const ready = modules.length === 1 && modules.includes("records");
        data = {
          modules: ["platform-core", ...modules],
          ready,
          profile: ready ? "edrms" : null,
          reason: ready
            ? ""
            : "This combination needs an isolated migration family and packaging acceptance before it can be released.",
        };
      } else {
        if (catalogDelay)
          await new Promise((resolve) => setTimeout(resolve, catalogDelay));
        data = {
          modules: {
            "platform-core": { requires: [] },
            records: { requires: ["platform-core"] },
            "hr-payroll": { requires: ["platform-core"] },
          },
          builder,
        };
      }
    } else if (path.endsWith("/product-definitions/")) {
      if (method === "GET" && productFailure) {
        const html = productFailure !== "schema";
        return route.fulfill({
          status: productFailure === "html200" ? 200 : html ? 500 : 503,
          contentType: html ? "text/html" : "application/json",
          body: html
            ? "<!doctype html><html><body>secret-debug-detail</body></html>"
            : JSON.stringify({
                code: "PRODUCT_SCHEMA_NOT_READY",
                detail:
                  "Product administration setup is incomplete. An operator must apply the product database migrations and restart the backend.",
              }),
        });
      }
      if (method === "POST") {
        writes.push({ path, payload: request.postDataJSON() });
        data = { ...product, ...request.postDataJSON(), id: 2 };
      } else data = [product, ...extraProducts];
    } else if (path.endsWith("/product-releases/")) {
      if (method === "POST") {
        if (buildFailure)
          return route.fulfill({
            status: 400,
            contentType: "application/json",
            body: JSON.stringify({
              detail: "This version already exists. Choose a new version.",
            }),
          });
        writes.push({ path, payload: request.postDataJSON() });
        data = { id: 2, status: "queued" };
      } else
        data = {
          count: 1,
          next: null,
          previous: null,
          results: [
            {
              id: 1,
              uid: "fixture-release",
              product_name: product.name,
              version: "1.0.0",
              tenant_name: "Fixture client",
              deployment_id: entitlement.deployment_id,
              status: "succeeded",
              source_revision: "a".repeat(40),
              failure: "",
              release_notes: "",
              published_at: publishedAt,
              licence: licenceIssued
                ? {
                    id: entitlement.id,
                    status: entitlement.license_status,
                    expiry_date: entitlement.expiry_date,
                  }
                : null,
            },
          ],
        };
    } else if (path.endsWith("/publication/")) {
      const payload = request.postDataJSON();
      writes.push({ path, payload });
      publishedAt = payload.publish ? new Date().toISOString() : null;
      data = { published_at: publishedAt };
    } else if (path.endsWith("/issue-license/")) {
      writes.push({ path, payload: request.postDataJSON() });
      licenceIssued = true;
      data = entitlement;
    } else if (path.endsWith("/product-entitlements/1/")) data = entitlement;
    else if (path.endsWith("/product-entitlements/"))
      data = { count: 1, next: null, previous: null, results: [entitlement] };
    else if (path.endsWith("/certificate/"))
      data = {
        certificate: "synthetic-certificate",
        public_key: "synthetic-public-key",
        license_key: "synthetic-client-key",
        deployment_id: entitlement.deployment_id,
        validation_mode: "online",
      };
    else if (path.endsWith("/renew/")) {
      writes.push({ path, payload: request.postDataJSON() });
      data = entitlement;
    } else if (path.endsWith("/tenants/"))
      data =
        url.searchParams.get("page") === "2"
          ? {
              results: [
                {
                  id: 1,
                  name: "Fixture client",
                  is_active: true,
                  status: "active",
                },
              ],
              next: null,
            }
          : {
              results: Array.from({ length: 100 }, (_, i) => ({
                id: i + 10,
                name: `Other organization ${i + 1}`,
                is_active: i !== 0,
                status: "active",
              })),
              next: "?page=2",
            };
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify(data),
      status: 200,
    });
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(base + "/platform/products", {
    waitUntil: "domcontentloaded",
    timeout: 60000,
  });
  await expect(
    page.getByRole("heading", { name: "Products & distribution" }),
  ).toBeVisible();
  await expect(
    page.getByRole("cell", { name: "Modules ready", exact: true }),
  ).toBeVisible();
  // A disabled runner must not prevent opening the form or selecting clients.
  await expect(
    page.getByRole("button", { name: "Generate package", exact: true }),
  ).toBeEnabled();
  await page
    .getByRole("button", {
      name: "Generate package for Client EDRMS",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("combobox", { name: "Product", exact: true }),
  ).toContainText("Client EDRMS");
  await expect(
    page.getByRole("region", { name: "Package generation requirements" }),
  ).toContainText("Build setup required");
  await page
    .getByRole("combobox", { name: "Client organization", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Search client organization", exact: true })
    .fill("Fixture");
  await page.getByRole("option", { name: "Fixture client" }).click();
  await expect(
    page.getByRole("combobox", { name: "Client organization", exact: true }),
  ).toContainText("Fixture client");
  await page.getByLabel("New release version").fill("1.1.0");
  await page
    .getByRole("button", { name: "Generate new deployment UUID" })
    .click();
  await expect(page.getByLabel("Client deployment UUID")).toHaveValue(
    /^[\da-f-]{36}$/,
  );
  await expect(
    page.getByRole("button", { name: "Queue verified build" }),
  ).toBeDisabled();
  await expect(page.locator("#build-queue-issues")).toContainText(
    "A build runner must be enabled",
  );
  await expect(page.locator("#build-queue-issues")).toContainText(
    "clean checkout",
  );
  await expect(page.locator("#build-queue-issues")).not.toContainText(
    "Enter a new release version",
  );
  await page.getByLabel("New release version").fill("invalid/version");
  await expect(page.getByLabel("New release version")).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await page.getByLabel("New release version").fill("1.1.0");
  await page.getByLabel("Client deployment UUID").fill("invalid-uuid");
  await expect(page.getByLabel("Client deployment UUID")).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await page
    .getByRole("button", { name: "Generate new deployment UUID" })
    .click();
  assert.equal(writes.length, 0);
  await page.screenshot({ path: `${out}/build-setup.png`, fullPage: true });
  // Refreshing setup preserves entries; a signing key is optional for manual issuance.
  builder = { ...builder, enabled: true, clean: true };
  await page
    .getByRole("button", { name: "Refresh requirements", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Queue verified build" }),
  ).toBeEnabled();
  await expect(page.getByLabel("New release version")).toHaveValue("1.1.0");
  await expect(page.locator("#build-queue-issues")).toHaveCount(0);
  // Polling valid cached requirements must not flicker the submit button off.
  catalogDelay = 2000;
  const refreshedCatalog = page.waitForResponse(
    (response) =>
      response.url().endsWith("/product-catalog/") &&
      response.request().method() === "GET",
  );
  await page
    .getByRole("button", { name: "Refresh requirements", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Checking...", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Queue verified build" }),
  ).toBeEnabled();
  await refreshedCatalog;
  catalogDelay = 0;
  buildFailure = true;
  await page.getByRole("button", { name: "Queue verified build" }).click();
  await expect(page.getByRole("alert")).toContainText(
    "This version already exists",
  );
  await expect(page.getByLabel("New release version")).toHaveValue("1.1.0");
  await expect(
    page.getByRole("combobox", { name: "Client organization", exact: true }),
  ).toContainText("Fixture client");
  buildFailure = false;
  await page.getByRole("button", { name: "Back", exact: true }).last().click();
  const leave = page.getByRole("alertdialog");
  if (await leave.isVisible())
    await leave.getByRole("button", { name: /discard|leave/i }).click();
  await page.screenshot({ path: `${out}/desktop.png`, fullPage: true });
  await page
    .getByRole("button", { name: "Create product", exact: true })
    .click();
  await page.getByLabel("Product name", { exact: true }).fill("HR preparation");
  await page.getByLabel("Permanent product code").fill("hr-preparation");
  await page.getByRole("combobox", { name: "Renewal", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Search renewal", exact: true })
    .fill("Automatic");
  await page
    .getByRole("option", { name: "Automatic annual extension" })
    .click();
  await page.getByRole("combobox", { name: "Validation", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Search validation", exact: true })
    .fill("Offline");
  await page
    .getByRole("option", { name: "Offline annual certificate" })
    .click();
  await page.getByRole("checkbox", { name: "hr-payroll", exact: true }).click();
  await expect(
    page.getByText("This combination needs an isolated migration family", {
      exact: false,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("checkbox", { name: "platform-core", exact: true }),
  ).toBeDisabled();
  await page.getByRole("button", { name: "Save product", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Generate package", exact: true }),
  ).toBeVisible();
  assert.deepEqual(writes[0].payload.modules.sort(), ["hr-payroll", "records"]);
  assert.equal(writes[0].payload.renewal_mode, "automatic");
  assert.equal(writes[0].payload.validation_mode, "offline");
  await page
    .getByRole("button", { name: "Generate package", exact: true })
    .click();
  await page.getByRole("combobox", { name: "Product", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Search product", exact: true })
    .fill("edrms");
  await page.getByRole("option", { name: /Client EDRMS/ }).click();
  await page.getByLabel("New release version").fill("1.1.0");
  await page
    .getByRole("combobox", { name: "Client organization", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Search client organization", exact: true })
    .fill("Fixture");
  await page.getByRole("option", { name: "Fixture client" }).click();
  await page
    .getByLabel("Client deployment UUID")
    .fill(entitlement.deployment_id);
  await page.getByRole("button", { name: "Queue verified build" }).click();
  await expect(page.getByText("Build queued", { exact: true })).toBeVisible();
  assert.equal(writes[1].payload.version, "1.1.0");
  assert.equal(writes[1].payload.deployment_id, entitlement.deployment_id);
  await expect(
    page.getByRole("tab", { name: "Releases", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  await page
    .getByRole("button", { name: "Issue licence", exact: true })
    .click();
  await expect(
    page.getByRole("tab", { name: "Annual licences" }),
  ).toHaveAttribute("aria-selected", "true");
  await expect(
    page.getByText("Annual licence ready", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Open activation settings", exact: true }),
  ).toBeVisible();
  assert.ok(writes[2].path.endsWith("/issue-license/"));
  await page.getByRole("tab", { name: "Releases", exact: true }).click();
  await page.getByRole("button", { name: "View licence", exact: true }).click();
  await expect(
    page.getByText("Licence details opened", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("tab", { name: "Annual licences" }),
  ).toHaveAttribute("aria-selected", "true");
  assert.equal(
    writes.length,
    3,
    "Viewing an existing licence must be read only.",
  );
  await page
    .getByRole("button", { name: "Open activation settings", exact: true })
    .click();
  await expect(page.getByLabel("Client licence settings")).toContainText(
    "SL_PRODUCT_LICENSE_REQUIRED=true",
  );
  await page.getByRole("button", { name: "Back", exact: true }).last().click();
  await page.getByRole("button", { name: "Renew one year" }).click();
  await expect(page.getByRole("alertdialog")).toContainText(
    "Extend this licence by one year?",
  );
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  assert.match(writes[3].payload.operation_id, /^[\da-f-]{36}$/);
  await page.getByRole("button", { name: "Activation", exact: true }).click();
  await expect(page.getByLabel("Client licence settings")).toContainText(
    "SL_PRODUCT_LICENSE_REQUIRED=true",
  );
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download certificate" }).click();
  assert.equal((await download).suggestedFilename(), "client.license");
  await page.getByRole("button", { name: "Back", exact: true }).last().click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("tab", { name: "Products", exact: true }).click();
  await page.screenshot({ path: `${out}/mobile.png`, fullPage: true });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
    "Page should not overflow horizontally",
  );
  // Every product can open the form; unsupported combinations explain their blocker.
  extraProducts = [
    {
      ...product,
      id: 3,
      name: "HR preparation",
      code: "hr-preparation",
      modules: ["hr-payroll"],
      resolved: {
        modules: ["platform-core", "hr-payroll"],
        ready: false,
        profile: null,
        reason: "This selection requires packaging isolation work.",
      },
    },
    {
      ...product,
      id: 4,
      name: "Automatic EDRMS",
      code: "automatic-edrms",
      auto_issue: true,
    },
  ];
  await page.reload({ waitUntil: "domcontentloaded" });
  await page
    .getByRole("button", {
      name: "Generate package for HR preparation",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("region", { name: "Package generation requirements" }),
  ).toContainText("This selection requires packaging isolation work.");
  await page
    .getByRole("combobox", { name: "Product", exact: true })
    .press("ArrowDown");
  await page
    .getByRole("combobox", { name: "Search product", exact: true })
    .fill("automatic-edrms");
  await page
    .getByRole("combobox", { name: "Search product", exact: true })
    .press("Enter");
  await expect(
    page.getByRole("combobox", { name: "Product", exact: true }),
  ).toContainText("Automatic EDRMS");
  await expect(
    page.getByRole("region", { name: "Package generation requirements" }),
  ).toContainText("Configure the licence signing key");
  await page.getByLabel("New release version").fill("2.0.0");
  await page
    .getByRole("button", { name: "Generate new deployment UUID" })
    .click();
  await page
    .getByRole("combobox", { name: "Client organization", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Search client organization", exact: true })
    .fill("Other organization 1");
  await expect(
    page.getByRole("option", { name: "Other organization 1", exact: true }),
  ).toHaveCount(0);
  await page
    .getByRole("combobox", { name: "Search client organization", exact: true })
    .fill("Fixture");
  await page.getByRole("option", { name: "Fixture client" }).click();
  await expect(
    page.getByRole("button", { name: "Queue verified build" }),
  ).toBeDisabled();
  await expect(page.locator("#build-queue-issues")).toContainText(
    "Configure the licence signing key",
  );
  await page.screenshot({ path: `${out}/generate-mobile.png`, fullPage: true });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 1,
    ),
    false,
    "Generate form should fit a mobile screen",
  );
  await page.getByRole("combobox", { name: "Product", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Search product", exact: true })
    .fill("Client EDRMS");
  await page.getByRole("option", { name: /Client EDRMS/ }).click();
  await expect(
    page.getByRole("button", { name: "Queue verified build" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Back", exact: true }).last().click();
  extraProducts = [];
  for (const failure of ["html500", "html200", "schema"]) {
    productFailure = failure;
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(page.getByRole("alert")).toContainText(
      failure === "schema"
        ? "product database migrations"
        : failure === "html500"
          ? "HTTP 500"
          : "HTTP 200",
    );
    await expect(
      page.getByRole("button", { name: "Create product", exact: true }),
    ).toBeDisabled();
    await expect(
      page.getByText(
        "Create a product to choose its modules and licence policy.",
        { exact: true },
      ),
    ).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("Unexpected token");
    await expect(page.locator("body")).not.toContainText("secret-debug-detail");
  }
  productFailure = null;
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect(
    page.getByRole("cell", { name: "Modules ready", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  // Organization Settings may remain mounted behind the Products workspace.
  await page.goto(base + "/platform/company-settings", {
    waitUntil: "domcontentloaded",
  });
  await expect(
    page.getByRole("button", { name: "Save Profile", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Save Profile", exact: true }).click();
  await expect(
    page.getByText("Organization profile saved", { exact: true }),
  ).toBeVisible();
  await page.goto(base + "/platform/products", {
    waitUntil: "domcontentloaded",
  });
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  assert.deepEqual(
    unscopedTenantRequests,
    [],
    "Tenant self calls must always include the selected organization.",
  );
  await expect(page.locator("body")).not.toContainText(
    "Platform superadmins must supply",
  );
  await page.getByRole("tab", { name: "Releases", exact: true }).click();
  await page
    .getByRole("button", { name: "Publish update", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Publish for clients", exact: true }),
  ).toBeDisabled();
  await page
    .getByLabel("Release notes and installation requirements")
    .fill("Tested upgrade; migration and restart required.");
  await page
    .getByRole("button", { name: "Publish for clients", exact: true })
    .click();
  await expect(
    page.getByText("Published for updates", { exact: true }),
  ).toBeVisible();
  assert.equal(writes.at(-1).payload.publish, true);
  await page
    .getByRole("button", { name: "Update publication", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Withdraw update", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Publish update", exact: true }),
  ).toBeVisible();
  assert.equal(writes.at(-1).payload.publish, false);
  await page.getByRole("tab", { name: "Annual licences", exact: true }).click();
  await expect(
    page.getByRole("columnheader", {
      name: "Reported installation",
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText("Version 1.0.0", { exact: true })).toBeVisible();
  await expect(page.getByText(/Last check:/)).toBeVisible();
  assert.deepEqual(errors, []);
  console.log(
    "PASS: licence issuance feedback, read-only licence viewing and activation, scoped organization reads/saves, searchable selectors, setup blockers, form recovery, release navigation, renewal, downloads, mobile layout and API-error recovery.",
  );
} finally {
  await browser.close();
}
