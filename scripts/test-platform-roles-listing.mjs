// Local browser regression with synthetic API fixtures. No real users or roles are changed.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";

const base = process.env.UI_TEST_URL || "http://127.0.0.1:5183";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const expect = baseExpect.configure({ timeout: 20000 });
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = "1";
const out = "output/platform-roles-review";
mkdirSync(out, { recursive: true });
const permission = {
  id: 71,
  name: "Can view document",
  codename: "view_document",
  content_type: { id: 1, app_label: "SL_Records", model: "document" },
};
const roles = Array.from({ length: 27 }, (_, index) => ({
  id: 1001 + index,
  name: `tenant:1:Role ${index + 1}`,
  display_name: `Role ${index + 1}`,
  scope: "tenant",
  is_editable: true,
  is_assignable: true,
  permissions: [],
}));
Object.assign(roles[0], {
  name: "tenant:1:Records Clerk",
  display_name: "Records Clerk",
});
Object.assign(roles[1], {
  name: "Protected role",
  display_name: "Protected role",
  scope: "system",
  is_editable: false,
  is_assignable: false,
});
const otherGroup = { id: 9000, name: "Other role" };
const users = Array.from({ length: 101 }, (_, index) => ({
  id: index + 1,
  username: `person${index + 1}`,
  first_name: "Person",
  last_name: String(index + 1),
  email: `person${index + 1}@example.test`,
  is_active: true,
  groups: [otherGroup],
}));
const admin = {
  id: 999,
  username: "roles.test.admin",
  first_name: "Roles",
  is_tenant_admin: true,
  active_role: "tenant_admin",
  organization_id: 1,
  tenant_id: 1,
  organization_code: "demo",
  organization_name: "Demo",
  permissions: [],
  memberships: [],
};
const writes = [],
  pages = [],
  errors = [];
let failPermissionSave = false;
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
});
await context.addInitScript((user) => {
  localStorage.setItem("sl-erp-token", "synthetic-roles-test-token");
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
  let data = {
    results: [],
    count: 0,
    data: {},
    pagination: { page: 1, total_pages: 1, total_count: 0 },
  };
  if (path.endsWith("/auth/me/")) data = admin;
  else if (path.includes("/tenants/self/"))
    data = { id: 1, name: "Demo", code: "demo", timezone: "Africa/Nairobi" };
  else if (path.includes("/workspace/navigation/"))
    data = { active_module_slugs: ["platform-core", "records"], sections: [] };
  else if (/\/tenants\/1\/settings\//.test(path))
    data = { workspace_name: "Demo ERP" };
  else if (path === "/api/platform/permissions/") {
    pages.push("permissions");
    data = [permission];
  } else if (path === "/api/platform/roles/" && method === "GET") {
    const page = Number(url.searchParams.get("page") || 1);
    pages.push(`roles:${page}`);
    data = {
      count: roles.length,
      results: roles.slice((page - 1) * 25, page * 25),
      next:
        page * 25 < roles.length
          ? `${base}/api/platform/roles/?page=${page + 1}`
          : null,
    };
  } else if (path === "/api/platform/users/" && method === "GET") {
    const page = Number(url.searchParams.get("page") || 1);
    pages.push(`users:${page}`);
    data = {
      count: users.length,
      results: users.slice((page - 1) * 100, page * 100),
      next: page === 1 ? `${base}/api/platform/users/?page=2` : null,
    };
  } else if (/\/users\/\d+\/$/.test(path)) {
    data = users.find((user) => user.id === Number(path.split("/").at(-2)));
  } else if (/\/users\/\d+\/assign-roles\/$/.test(path)) {
    const payload = request.postDataJSON(),
      user = users.find((user) => user.id === Number(path.split("/").at(-3)));
    writes.push({ method, path, payload });
    const groups = payload.group_ids.map((id) => ({
      id,
      name: roles.find((role) => role.id === id)?.name || `Retained ${id}`,
    }));
    user.groups = payload.replace_existing
      ? groups
      : [
          ...user.groups,
          ...groups.filter(
            (group) =>
              !user.groups.some((existing) => existing.id === group.id),
          ),
        ];
    data = { data: user };
  } else if (/\/roles\/\d+\/$/.test(path)) {
    const id = Number(path.split("/").at(-2)),
      index = roles.findIndex((role) => role.id === id);
    if (method === "PATCH") {
      const payload = request.postDataJSON();
      writes.push({ method, path, payload });
      if (payload.permission_ids && failPermissionSave)
        return route.fulfill({
          status: 503,
          json: { detail: "Synthetic save failure" },
        });
      if (payload.permission_ids)
        roles[index].permissions = payload.permission_ids.map(() => permission);
      if (payload.name)
        Object.assign(roles[index], {
          name: `tenant:1:${payload.name}`,
          display_name: payload.name,
        });
      data = roles[index];
    } else if (method === "DELETE") {
      writes.push({ method, path });
      roles.splice(index, 1);
      return route.fulfill({ status: 204 });
    } else data = roles[index];
  } else if (!["GET", "HEAD"].includes(method))
    throw new Error(`Unexpected synthetic mutation ${method} ${path}`);
  await route.fulfill({ json: data });
});
const page = await context.newPage();
page.on("pageerror", (error) => errors.push(error.message));
const active = () => page.locator("[data-workspace-record-page]:visible");
const back = () => page.getByRole("button", { name: "Back", exact: true });
const search = () =>
  page
    .getByRole("textbox", { name: "Search displayed records", exact: true })
    .filter({ visible: true });
async function action(role, name) {
  await page
    .getByRole("button", { name: `Actions for ${role}`, exact: true })
    .click();
  await page.getByRole("menuitem", { name, exact: true }).click();
}
async function checkPage(title) {
  await expect(active()).toHaveCount(1);
  await expect(
    active().getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(back()).toHaveCount(1);
}
try {
  await page.goto(base + "/platform/roles", {
    waitUntil: "domcontentloaded",
    timeout: 60000,
  });
  await expect(
    page.getByRole("table", { name: "Role directory" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Records Clerk", exact: true }),
  ).toBeVisible();
  assert.ok(pages.includes("roles:2"), "Fetches all role pages");
  assert.ok(
    !pages.includes("permissions"),
    "Loads permissions only when requested",
  );
  await page
    .getByRole("button", { name: "Actions for Protected role" })
    .click();
  for (const name of ["Assign users", "Rename", "Delete"])
    await expect(
      page.getByRole("menuitem", { name, exact: true }),
    ).toBeDisabled();
  await page.keyboard.press("Escape");

  await action("Records Clerk", "Permissions");
  await checkPage("Permissions · Records Clerk");
  await active().getByRole("checkbox", { name: "View", exact: true }).click();
  page.once("dialog", (dialog) => dialog.dismiss());
  await back().click();
  await expect(
    active().getByRole("checkbox", { name: "View", exact: true }),
  ).toBeChecked();
  failPermissionSave = true;
  await active()
    .getByRole("button", { name: "Save Permissions", exact: true })
    .click();
  await expect(
    page.getByText("Synthetic save failure", { exact: true }).first(),
  ).toBeVisible();
  await expect(active()).toHaveCount(1);
  failPermissionSave = false;
  await active()
    .getByRole("button", { name: "Save Permissions", exact: true })
    .click();
  await expect(active()).toHaveCount(0);
  assert.deepEqual(
    roles[0].permissions.map((value) => value.id),
    [71],
  );

  await search().fill("Records Clerk");
  await action("Records Clerk", "Assign users");
  await checkPage("Assign users · Records Clerk");
  await expect.poll(() => pages.includes("users:2")).toBe(true);
  await search().fill("person101@");
  await page
    .getByRole("button", {
      name: "Assign person101 to Records Clerk",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("button", {
      name: "Remove person101 from Records Clerk",
      exact: true,
    }),
  ).toBeVisible();
  assert.deepEqual(writes.at(-1).payload, {
    group_ids: [1001],
    replace_existing: false,
  });
  assert.deepEqual(
    users[100].groups.map((group) => group.id),
    [9000, 1001],
  );
  // Another role was granted after the directory loaded. Removal reads it fresh.
  users[100].groups.push({ id: 9001, name: "Concurrent role" });
  await page
    .getByRole("button", {
      name: "Remove person101 from Records Clerk",
      exact: true,
    })
    .click();
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Remove user", exact: true })
    .click();
  await expect(
    page.getByRole("button", {
      name: "Assign person101 to Records Clerk",
      exact: true,
    }),
  ).toBeVisible();
  assert.deepEqual(writes.at(-1).payload, {
    group_ids: [9000, 9001],
    replace_existing: true,
  });
  await back().click();
  await expect(active()).toHaveCount(0);
  await expect(search()).toHaveValue("Records Clerk");

  await action("Records Clerk", "Rename");
  await checkPage("Rename role · Records Clerk");
  await page.getByLabel("Role name", { exact: true }).fill("Records Officer");
  await page
    .getByRole("button", { name: "Save role name", exact: true })
    .click();
  await expect(active()).toHaveCount(0);
  await search().fill("");
  await expect(
    page.getByRole("button", { name: "Records Officer", exact: true }),
  ).toBeVisible();

  await action("Role 3", "Delete");
  await page
    .getByRole("alertdialog")
    .getByRole("button", { name: "Delete role", exact: true })
    .click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Role 3", exact: true }),
  ).toHaveCount(0);

  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.screenshot({
      path: `${out}/roles-${width}.png`,
      timeout: 15000,
    });
    await action("Records Officer", "Assign users");
    await checkPage("Assign users · Records Officer");
    await page.screenshot({
      path: `${out}/assign-users-${width}.png`,
      timeout: 15000,
    });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    await back().click();
    await expect(active()).toHaveCount(0);
    await action("Records Officer", "Permissions");
    await checkPage("Permissions · Records Officer");
    await page.screenshot({
      path: `${out}/permissions-${width}.png`,
      timeout: 15000,
    });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    await back().click();
    await expect(active()).toHaveCount(0);
  }
  assert.deepEqual(errors, []);
  console.log(
    "PASS: role listing, protected actions, paginated directories, permission save/retry and leave guard, assignment/removal preserving other roles, rename, 204 deletion, desktop/mobile page navigation and retained list search. All writes used synthetic API fixtures.",
  );
} catch (error) {
  await page
    .screenshot({ path: `${out}/failure.png`, timeout: 15000 })
    .catch(() => {});
  throw error;
} finally {
  await browser.close();
}
