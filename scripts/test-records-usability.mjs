/** Run only against disposable local acceptance data, never a live organization. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
const expect = baseExpect.configure({ timeout: 30000 });

const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5175";
assert.ok(
  ["127.0.0.1", "localhost"].includes(new URL(base).hostname),
  "Acceptance tests require an isolated local server.",
);
const fixture = JSON.parse(
  readFileSync(
    process.env.RECORDS_TEST_AUTH || "output/records-acceptance/auth.json",
    "utf8",
  ),
);
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1366, height: 900 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  fixture.token,
);
const page = await context.newPage();
const runtimeErrors = [];
page.on("pageerror", (error) => runtimeErrors.push(error.message));
const headers = { Authorization: `Token ${fixture.token}` };
async function api(path, options) {
  const response = await context.request.fetch(`${base}/api/${path}`, {
    headers,
    ...options,
  });
  assert.ok(
    response.ok(),
    `${path}: ${response.status()} ${await response.text()}`,
  );
  return response.json();
}
async function reason(value) {
  await page.getByLabel("Reason / change description").fill(value);
}
async function closeUnsaved(button) {
  page.once("dialog", (dialog) => dialog.accept());
  await button.click();
}
mkdirSync("output/records-acceptance/screenshots", { recursive: true });
try {
  await page.goto(`${base}/records?q=EDMS-DEMO&page_size=5`);
  await expect(
    page.getByRole("heading", { name: "Documents", exact: true }),
  ).toBeVisible();
  await expect(page.locator("tbody tr:visible")).toHaveCount(5);
  const originalQuery = new URL(page.url()).searchParams;
  await page
    .locator(".records-repository-file a")
    .first()
    .click();
  await expect(
    page.getByRole("tab", { name: "History", exact: true }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "History", exact: true }).click();
  assert.equal(new URL(page.url()).searchParams.get("tab"), "history");
  await page.getByRole("navigation", { name: "Document breadcrumb", exact: true }).getByRole("link").click();
  await expect(page.locator("tbody tr:visible")).toHaveCount(5);
  assert.equal(
    new URL(page.url()).searchParams.get("q"),
    originalQuery.get("q"),
  );
  console.log("PASS: search, pagination and return context");

  await page.getByRole("button", { name: "Add document", exact: true }).click();
  const title = `Acceptance contract ${Date.now()}`;
  await page.getByLabel("Title *", { exact: true }).fill(title);
  await page
    .getByRole("combobox", { name: "Document template", exact: true })
    .click();
  await page.getByRole("option", { name: "Contracts", exact: true }).click();
  await expect(
    page.getByLabel("Contract number *", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: title, exact: true }),
  ).toBeVisible();
  const id = /\/records\/(\d+)/.exec(page.url())[1];
  await page
    .getByRole("button", { name: "More document actions", exact: true })
    .click();
  let document = await api(`records/documents/${id}/`);
  assert.ok(document.readiness.registration.file);
  assert.ok(document.readiness.registration["metadata.contract_number"]);
  await page.getByRole("button", { name: "Register", exact: true }).click();
  await reason("Acceptance registration readiness check");
  await page
    .getByRole("button", { name: "Register document", exact: true })
    .click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Please check these details" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: /Upload a file before registration/ })
    .click();
  await page.getByLabel("New file", { exact: true }).setInputFiles({
    name: "acceptance-contract.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(`Acceptance contract ${id}`),
  });
  await reason("Provide initial contract file");
  await page
    .getByRole("button", { name: "Upload new version", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Edit metadata", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Edit metadata", exact: true })
    .click();
  await page
    .getByLabel("Contract number *", { exact: true })
    .fill(`ACCEPTANCE-${id}`);
  if (await page.getByLabel("Supplier *", { exact: true }).count())
    await page
      .getByLabel("Supplier *", { exact: true })
      .fill("Acceptance supplier");
  await reason("Complete contract details");
  await page
    .getByRole("button", { name: "Save document details", exact: true })
    .click();
  await page.getByRole("button", { name: "Register", exact: true }).click();
  await reason("Register complete contract");
  await page
    .getByRole("button", { name: "Register document", exact: true })
    .click();
  await expect
    .poll(async () => (await api(`records/documents/${id}/`)).record_status)
    .toBe("registered");
  console.log(
    "PASS: incomplete draft, all blockers, file upload, metadata correction and registration",
  );

  await page
    .getByRole("button", { name: "Submit for approval", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "Open approval inbox" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Open approval inbox" }).click();
  await expect(
    page.getByRole("button", { name: "Download submitted file" }),
  ).toBeVisible();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download submitted file" }).click();
  assert.equal(
    (await downloadPromise).suggestedFilename(),
    "acceptance-contract.txt",
  );
  await page.getByRole("tab", { name: "Comments", exact: true }).click();
  await page
    .getByPlaceholder("Add a comment for the next approver or audit trail...")
    .fill("Reviewed the pinned acceptance contract version.");
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect
    .poll(async () => (await api(`records/documents/${id}/`)).workflow_status)
    .toBe("approved");
  await page.goto(`${base}/records/${id}`);
  await expect(
    page.getByRole("button", { name: "Declare official record", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Declare official record", exact: true })
    .click();
  await reason("Declare approved acceptance record");
  await page
    .getByRole("button", { name: "Declare official record", exact: true })
    .click();
  await expect
    .poll(async () => (await api(`records/documents/${id}/`)).record_status)
    .toBe("record");
  await expect(
    page.getByRole("button", { name: "Edit metadata", exact: true }),
  ).toHaveCount(0);
  console.log(
    "PASS: exact review, authenticated evidence download, approval and declaration",
  );

  for (const [width, height] of [
    [1366, 900],
    [768, 600],
    [390, 844],
    [320, 568],
    [844, 390],
  ]) {
    await page.setViewportSize({ width, height });
    await page.goto(`${base}/records/${fixture.document}?tab=versions`);
    await expect(
      page.getByRole("button", { name: "Preview PDF", exact: true }).first(),
    ).toBeVisible();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
      `Page overflows at ${width}`,
    );
    await page
      .getByRole("button", { name: "Preview PDF", exact: true })
      .first()
      .click();
    const modal = page.locator("[data-workspace-record-page]:visible");
    await expect(modal).toBeVisible();
    await expect(modal.locator("canvas[data-rendered-page]")).toBeVisible({
      timeout: 30000,
    });
    const box = await modal.boundingBox();
    assert.ok(
      box.x >= -1 && box.x + box.width <= width + 1,
      `PDF modal exceeds viewport at ${width}`,
    );
    await expect(
      modal.getByRole("button", { name: "Back", exact: true }).first(),
    ).toBeVisible();
    await page.screenshot({
      path: `output/records-acceptance/screenshots/pdf-${width}.png`,
    });
    await page.keyboard.press("Escape");
    await expect(modal).toHaveCount(0);
  }
  console.log(
    "PASS: PDF preview and viewport bounds at five desktop/tablet/phone sizes",
  );
  await page.setViewportSize({ width: 1366, height: 900 });
  await page.goto(`${base}/records/configuration?kind=data-classes`);
  await page
    .getByText("Setup guide and template preview", { exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Preview document template", exact: true })
    .click();
  await page.getByRole("option", { name: "Contracts", exact: true }).click();
  await expect(
    page.getByLabel("Contract number *", { exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "output/records-acceptance/screenshots/configuration.png",
    fullPage: true,
  });
  await page.goto(`${base}/records`);
  await page.getByRole("button", { name: "Add document", exact: true }).click();
  let form = page.locator("[data-workspace-record-page]:visible");
  await expect(form.getByLabel("Title *", { exact: true })).toBeFocused();
  await page.keyboard.type("Unsaved keyboard draft");
  await page.keyboard.press("Tab");
  await expect(
    form.getByRole("combobox", { name: "Document template", exact: true }),
  ).toBeFocused();
  for (const control of await form.getByRole("combobox").all())
    await expect(control).toHaveAccessibleName(/\S/);
  let confirmationCount = 0;
  page.once("dialog", async (dialog) => {
    confirmationCount++;
    await dialog.dismiss();
  });
  await page.keyboard.press("Escape");
  await expect(form).toBeVisible();
  await expect(form.getByLabel("Title *", { exact: true })).toHaveValue(
    "Unsaved keyboard draft",
  );
  assert.equal(confirmationCount, 1);
  page.once("dialog", async (dialog) => {
    confirmationCount++;
    await dialog.accept();
  });
  await page.keyboard.press("Escape");
  await expect(form).toHaveCount(0);
  assert.equal(confirmationCount, 2);
  console.log(
    "PASS: keyboard focus, named selectors and one unsaved-change confirmation per close attempt",
  );

  await page
    .getByRole("button", { name: "Add multiple documents", exact: true })
    .click();
  form = page.locator("[data-workspace-record-page]:visible");
  const batchName = `batch-acceptance-${Date.now()}.txt`;
  await form
    .getByLabel("Files or scanned images", { exact: true })
    .setInputFiles([
      {
        name: batchName,
        mimeType: "text/plain",
        buffer: Buffer.from(batchName),
      },
      { name: "empty.txt", mimeType: "text/plain", buffer: Buffer.alloc(0) },
    ]);
  await form
    .getByRole("button", { name: "Save pending drafts", exact: true })
    .click();
  await expect(
    form.getByRole("link", { name: /saved.*open draft/ }),
  ).toHaveCount(1);
  await expect(
    form.getByRole("button", { name: "Save pending drafts", exact: true }),
  ).toBeEnabled();
  await form
    .getByRole("button", { name: "Save pending drafts", exact: true })
    .click();
  await expect(
    form.getByRole("button", { name: "Save pending drafts", exact: true }),
  ).toBeEnabled();
  assert.equal(
    (
      await api(
        `records/documents/?q=${encodeURIComponent(batchName.replace(/\.txt$/, ""))}`,
      )
    ).count,
    1,
  );
  await form.getByRole("button", { name: "Remove file", exact: true }).click();
  await page.keyboard.press("Escape");
  await expect(form).toHaveCount(0);
  console.log(
    "PASS: batch partial failure and retry preserve successful rows without duplicate uploads",
  );
  await page.goto(`${base}/platform/workflows`);
  await page.getByRole("button", { name: "New Workflow", exact: true }).click();
  await page.getByRole("button", { name: /Repository document/ }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  const approvalMode = page.getByRole("combobox", {
    name: "Approval requirement for step 1",
    exact: true,
  });
  await approvalMode.click();
  await page
    .getByRole("option", { name: "Every group member", exact: true })
    .click();
  await expect(approvalMode).toContainText("Every group member");
  await approvalMode.click();
  await page
    .getByRole("option", {
      name: "A specified number of group members",
      exact: true,
    })
    .click();
  await page
    .getByRole("spinbutton", {
      name: "Required distinct approvals",
      exact: true,
    })
    .fill("2");
  await expect(
    page.getByRole("spinbutton", {
      name: "Required distinct approvals",
      exact: true,
    }),
  ).toHaveValue("2");
  page.once("dialog", (dialog) => dialog.accept());
  await page.keyboard.press("Escape");
  console.log(
    "PASS: repository workflow setup exposes named officers and all-members/quorum requirements",
  );
  assert.deepEqual(runtimeErrors, []);
  console.log(
    "PASS: resolved configuration preview; no browser runtime errors",
  );
} finally {
  await page
    .screenshot({
      path: "output/records-acceptance/screenshots/last-state.png",
      fullPage: true,
    })
    .catch(() => {});
  await browser.close();
}
