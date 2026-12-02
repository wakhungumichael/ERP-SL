/** Local disposable data only; verifies configuration, not physical scanner control. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { chromium, expect as baseExpect } from "@playwright/test";
const expect = baseExpect.configure({ timeout: 30000 });
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5177";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const fixture = JSON.parse(
  readFileSync(
    process.env.RECORDS_TEST_AUTH || "output/records-acceptance/auth.json",
    "utf8",
  ),
);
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
page.on("pageerror", (e) => errors.push(e.message));
mkdirSync("output/records-capture", { recursive: true });
const name = `[DEMO] Scan intake ${Date.now()}`;
await page.route("**/api/records/capture-health/", (route) =>
  route.fulfill({
    json: {
      ocr_engine: "missing_or_unavailable",
      pdf_renderer: "missing",
      languages: [],
      office_converter: "missing",
      folder_aliases: [],
    },
  }),
);
await page.route("**/api/records/scanner-stations/", (route) =>
  route.fulfill({ json: [] }),
);
try {
  await page.goto(`${base}/records/capture?section=scanner`);
  await expect(
    page.getByRole("heading", { name: "Scanner connections", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Scanner workstations", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Scan document", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("No scanner workstation connected", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Add scanner" })).toBeVisible();
  await page.goto(`${base}/records/capture?section=ocr`);
  await expect(
    page.getByText("Text recognition needs setup", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Upload only", { exact: true })).toHaveCount(0);
  await expect(
    page.getByText("Installed language codes", { exact: true }),
  ).not.toBeVisible();
  await page
    .getByText("Administrator setup & technical details", { exact: true })
    .click();
  await expect(
    page.getByText("Installed language codes", { exact: true }),
  ).toBeVisible();
  await page
    .getByText("Administrator setup & technical details", { exact: true })
    .click();
  await page.goto(`${base}/records/capture?section=profiles`);
  await page
    .getByRole("button", { name: "Add capture profile", exact: true })
    .click();
  await page.getByLabel("Profile name", { exact: true }).fill(name);
  await page
    .getByRole("combobox", { name: "Text recognition language", exact: true })
    .click();
  await page
    .getByRole("option", { name: "English + Swahili", exact: true })
    .click();
  await page
    .getByLabel("Pages to process for text recognition", { exact: true })
    .fill("7");
  await page
    .getByRole("combobox", { name: "Default confidentiality", exact: true })
    .click();
  await page.getByRole("option", { name: "restricted", exact: true }).click();
  await page
    .getByRole("button", { name: "Save capture profile", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: `Edit ${name}`, exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: `Edit ${name}`, exact: true }).click();
  await expect(
    page.getByRole("combobox", {
      name: "Text recognition language",
      exact: true,
    }),
  ).toHaveText("English + Swahili");
  await page.getByText("Advanced profile settings", { exact: true }).click();
  await expect(page.getByLabel("Profile code", { exact: true })).toHaveValue(
    /^capture-\d+$/,
  );
  await expect(
    page.getByLabel("Custom language codes", { exact: true }),
  ).toHaveValue("eng+swa");
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(page.locator("[data-workspace-record-page]:visible")).not.toBeVisible();
  await page
    .getByRole("heading", { name: "Capture profiles", exact: true })
    .scrollIntoViewIfNeeded();
  await page.screenshot({
    path: "output/records-capture/settings-desktop.png",
    fullPage: true,
  });
  await page.goto(`${base}/records`);
  await page.getByRole("button", { name: "Add document", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Capture profile", exact: true })
    .click();
  await page.getByRole("option", { name, exact: true }).click();
  await page.getByLabel("Title *", { exact: true }).fill(name);
  await page
    .locator("[data-workspace-record-page]:visible")
    .locator('input[name="file"]')
    .setInputFiles({
      name: "capture-settings.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(name),
    });
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  const id = /\/records\/(\d+)/.exec(page.url())[1];
  const response = await context.request.get(
    `${base}/api/records/documents/${id}/`,
    { headers: { Authorization: `Token ${fixture.token}` } },
  );
  assert.equal(response.status(), 200);
  const record = await response.json();
  assert.equal(record.confidentiality, "restricted");
  assert.equal(record.versions[0].capture_settings.ocr_language, "eng+swa");
  assert.equal(record.versions[0].capture_settings.max_pages, 7);
  await page.getByRole("tab", { name: "Versions", exact: true }).click();
  await page.getByRole("button", { name: "View version details", exact: true }).click();
  await expect(
    page.getByText(`Capture profile: ${name}`, { exact: false }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Back", exact: true }).click();
  for (const width of [390, 320]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto(`${base}/records/capture?section=ocr`);
    await expect(
      page.getByRole("heading", {
        name: "OCR settings",
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      page.getByText("Text recognition needs setup", { exact: true }),
    ).toBeVisible();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    await page.screenshot({
      path: `output/records-capture/settings-${width}.png`,
      fullPage: true,
    });
    await page
      .getByRole("heading", {
        name: "Text recognition",
        exact: true,
      })
      .scrollIntoViewIfNeeded();
    await page.screenshot({
      path: `output/records-capture/text-recognition-${width}.png`,
    });
  }
  await page.goto(`${base}/records/capture?section=scanner`);
  await page
    .getByRole("button", { name: "Scan document", exact: true })
    .click();
  await expect(page.locator("[data-workspace-record-page]:visible")).toBeVisible();
  await expect(
    page.getByText("No scanner station is connected.", { exact: false }),
  ).toBeVisible();
  await page.locator("[data-workspace-record-page]:visible").getByRole("button", { name: "Back", exact: true }).click();
  await expect(page.locator("[data-workspace-record-page]:visible")).not.toBeVisible();
  // Simulated tool/connection states exercise feedback only; no scan job is submitted.
  let renderer = "ready";
  await page.route("**/api/records/capture-health/", (route) =>
    route.fulfill({
      json: {
        ocr_engine: "ready",
        pdf_renderer: renderer,
        languages: ["eng", "swa"],
        office_converter: "missing",
        folder_aliases: [],
        note: "Simulated health state",
      },
    }),
  );
  await page.goto(`${base}/records/capture?section=ocr`);
  await page.getByRole("button", { name: "Check again", exact: true }).click();
  await expect(
    page.getByText("Text recognition tools are available on this server", {
      exact: true,
    }),
  ).toBeVisible();
  renderer = "missing";
  await page.getByRole("button", { name: "Check again", exact: true }).click();
  await expect(
    page.getByText(
      "Image text recognition available; scanned PDFs need setup",
      { exact: true },
    ),
  ).toBeVisible();
  let lastSeen = new Date().toISOString();
  await page.route("**/api/records/scanner-stations/", (route) =>
    route.fulfill({
      json: [
        { id: 987654, name: "Simulated workstation", last_seen: lastSeen },
      ],
    }),
  );
  await page.goto(`${base}/records/capture?section=scanner`);
  await page
    .getByRole("button", { name: "Refresh connections", exact: true })
    .click();
  await expect(
    page.getByText("1 scanner workstation is online", { exact: true }),
  ).toBeVisible();
  lastSeen = "2020-01-01T00:00:00Z";
  await page
    .getByRole("button", { name: "Refresh connections", exact: true })
    .click();
  await expect(
    page.getByText("Scanner workstations are offline", { exact: true }),
  ).toBeVisible();
  assert.deepEqual(errors, []);
  console.log(
    "PASS: clear scanner/OCR status, setup links, collapsed technical guidance, named languages, applied profile defaults, pinned OCR settings and phone layouts. No physical scanner was tested.",
  );
} catch (error) {
  await page.screenshot({ path: "output/records-capture/failure.png" });
  console.log((await page.locator("body").innerText()).slice(-2200), errors);
  throw error;
} finally {
  await browser.close();
}
