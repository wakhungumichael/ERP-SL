/** Run only against a disposable local database; never connects to Microsoft or hardware. */
import assert from "node:assert/strict";
import { readFileSync, mkdirSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { chromium, expect as baseExpect } from "@playwright/test";
const base = process.env.RECORDS_TEST_URL || "http://127.0.0.1:5179";
assert.ok(["127.0.0.1", "localhost"].includes(new URL(base).hostname));
const auth = JSON.parse(
  readFileSync(
    process.env.RECORDS_TEST_AUTH || "output/edrms-connectors/auth.json",
    "utf8",
  ),
);
const expect = baseExpect.configure({ timeout: 30000 });
async function api(path, method = "GET", data) {
  const response = await fetch(`${base}/api/records/${path}`, {
    method,
    headers: {
      Authorization: `Token ${auth.token}`,
      ...(data ? { "Content-Type": "application/json" } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  assert.ok(response.ok, `${method} ${path}: HTTP ${response.status}`);
  return response.status === 204 ? null : response.json();
}
const browser = await chromium.launch({ channel: "chrome", headless: true });
const context = await browser.newContext({
  viewport: { width: 1440, height: 1000 },
});
await context.addInitScript(
  (token) => localStorage.setItem("sl-erp-token", token),
  auth.token,
);
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
mkdirSync("output/edrms-connectors/screenshots", { recursive: true });
const stamp = Date.now();
execFileSync(
  process.env.RECORDS_TEST_PYTHON ||
    (process.platform === "win32"
      ? ".venv/Scripts/python.exe"
      : ".venv/bin/python"),
  [
    "-c",
    `
import sys
from zipfile import ZipFile, ZIP_DEFLATED
with ZipFile('output/edrms-connectors/word-fixture.docx','w',ZIP_DEFLATED) as a:
 a.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
 a.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
 a.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>EDRMS Office acceptance fixture '+sys.argv[1]+'</w:t></w:r></w:p><w:p><w:r><w:t>Synthetic Word preview and editor setup test.</w:t></w:r></w:p><w:sectPr/></w:body></w:document>')
from PIL import Image, ImageDraw
image = Image.new('RGB', (400,200), 'white')
ImageDraw.Draw(image).text((20,50), 'SYNTHETIC SCANNER TEST '+sys.argv[1], fill='black')
image.save('output/edrms-connectors/scan-fixture.png')
`,
    String(stamp),
  ],
);
let stationId, clientId;
try {
  const found = await api("documents/?q=EDMS-DEMO-005");
  const document = found.results.find((d) => d.reference === "EDMS-DEMO-005");
  assert.ok(document, "Seeded incoming text example exists");
  let requests = 0;
  page.on("request", (r) => {
    if (r.url().includes(`/documents/${document.id}/versions/1/preview/`))
      requests++;
  });
  await page.goto(`${base}/records/${document.id}`);
  const text = page.locator("[data-record-text]:visible");
  await expect(text).toContainText("Incoming supplier clarification");
  const before = requests;
  for (const width of [768, 390, 320, 1440]) {
    await page.setViewportSize({ width, height: 950 });
    await expect(text).toContainText("Synthetic content");
    await page.waitForTimeout(350);
    assert.equal(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
      true,
    );
  }
  assert.equal(
    requests,
    before,
    "Resizing does not refetch or clear the text preview",
  );
  await page.screenshot({
    path: "output/edrms-connectors/screenshots/text-preview.png",
    fullPage: true,
  });
  await page.goto(`${base}/records/integrations`);
  await expect(
    page.getByRole("heading", { name: "Integrations", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: "Connect Microsoft account",
      exact: true,
    }),
  ).toBeDisabled();
  await page.goto(`${base}/records/capture?section=scanner`);
  await page
    .getByLabel("Workstation name", { exact: true })
    .fill(`[DEMO] Browser station ${stamp}`);
  await page
    .getByRole("button", { name: "Register scanner station", exact: true })
    .click();
  await expect(page.getByLabel("New scanner workstation key")).toBeVisible();
  const stationKey = await page
    .getByLabel("New scanner workstation key")
    .inputValue();
  const station = (await api("scanner-stations/")).find((s) =>
    s.name.endsWith(String(stamp)),
  );
  stationId = station.id;
  async function agent(data, multipart = false) {
    const response = await fetch(`${base}/api/records/scanner-agent/`, {
      method: "POST",
      headers: {
        Authorization: `Scanner ${stationKey}`,
        ...(!multipart ? { "Content-Type": "application/json" } : {}),
      },
      body: multipart ? data : JSON.stringify(data),
    });
    assert.ok(response.ok, `Station HTTP ${response.status}`);
    return response.json();
  }
  await agent({});
  const profile = await api("configuration/capture-profiles/", "POST", {
    code: `browser-${stamp}`,
    name: `[DEMO] Browser OCR ${stamp}`,
    max_pages: 2,
    ocr_language: "eng",
    ocr_enabled: true,
  });
  await page.goto(`${base}/records`);
  await page
    .getByRole("button", { name: "Scan document", exact: true })
    .click();
  const dialog = page.locator("[data-workspace-record-page]:visible");
  await dialog
    .getByLabel("Scanner station", { exact: true })
    .click();
  await page.getByRole("option").filter({ hasText: station.name }).click();
  await dialog
    .getByLabel("Capture / OCR profile", { exact: true })
    .click();
  await page.getByRole("option", { name: profile.name, exact: true }).click();
  await dialog.getByRole("button", { name: "Start scan", exact: true }).click();
  await expect(dialog.getByRole("status")).toContainText("queued");
  const claimed = await agent({});
  assert.equal(claimed.job.status, "claimed");
  const form = new FormData();
  form.set("job", String(claimed.job.id));
  form.set(
    "file",
    new Blob([readFileSync("output/edrms-connectors/scan-fixture.png")], {
      type: "image/png",
    }),
    `browser-scan-${stamp}.png`,
  );
  const completed = await agent(form, true);
  assert.equal(completed.status, "completed");
  await expect(
    dialog.getByRole("button", { name: "Open scanned draft", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "output/edrms-connectors/screenshots/scan-completed.png",
    fullPage: true,
  });
  await dialog
    .getByRole("button", { name: "Open scanned draft", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: `browser-scan-${stamp}`, exact: true }),
  ).toBeVisible();
  await page.goto(`${base}/records/integrations`);
  await page
    .getByLabel("External system name", { exact: true })
    .fill(`[DEMO] Browser client ${stamp}`);
  await page.getByRole("checkbox", { name: "capture", exact: true }).check();
  await page
    .getByRole("button", { name: "Issue scoped API key", exact: true })
    .click();
  const apiKey = await page
    .getByLabel("New integration credential")
    .inputValue();
  clientId = (await api("integration-clients/")).find((c) =>
    c.name.endsWith(String(stamp)),
  ).id;
  const external = await fetch(`${base}/api/records/exchange/documents/`, {
    headers: { Authorization: `EDRMS ${apiKey}` },
  });
  assert.equal(external.status, 200);
  const wrong = await fetch(`${base}/api/records/exchange/documents/`, {
    headers: { Authorization: `EDRMS ${apiKey}` },
    method: "POST",
    body: JSON.stringify({ title: "No key" }),
  });
  assert.ok([400, 415].includes(wrong.status));
  await page
    .getByRole("button", { name: "Hide saved key", exact: true })
    .click();
  await page.screenshot({
    path: "output/edrms-connectors/screenshots/integrations-desktop.png",
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth + 1,
    ),
    true,
  );
  await page
    .getByRole("button", { name: "Issue scoped API key", exact: true })
    .scrollIntoViewIfNeeded();
  await page.screenshot({
    path: "output/edrms-connectors/screenshots/integrations-phone.png",
    fullPage: true,
  });
  const wordUpload = new FormData();
  wordUpload.set(
    "data",
    JSON.stringify({ title: `[DEMO] Office UI ${stamp}` }),
  );
  wordUpload.set(
    "file",
    new Blob([readFileSync("output/edrms-connectors/word-fixture.docx")]),
    `office-fixture-${stamp}.docx`,
  );
  const wordResult = await fetch(`${base}/api/records/documents/`, {
    method: "POST",
    headers: { Authorization: `Token ${auth.token}` },
    body: wordUpload,
  });
  assert.equal(wordResult.status, 201);
  const word = await wordResult.json();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`${base}/records/${word.id}`);
  await expect(page.locator("[data-record-text]:visible")).toContainText(
    "EDRMS Office acceptance fixture",
  );
  await page
    .getByRole("button", { name: "Edit in Word", exact: true })
    .click();
  const office = page.locator("[data-workspace-record-page]:visible");
  await expect(
    office.getByRole("heading", {
      name: "Word editing",
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    office.getByRole("button", {
      name: "Prepare Office working copy",
      exact: true,
    }),
  ).toBeDisabled();
  await expect(
    office.getByRole("link", { name: "Integrations", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: "output/edrms-connectors/screenshots/office-setup.png",
    fullPage: true,
  });
  assert.deepEqual(errors, []);
  console.log(
    "PASS: stable text preview across four widths; scanner registration, queue, upload and draft; scoped API issuance/read; Word text preview and Microsoft editor setup; responsive integrations. No hardware or Microsoft service was contacted.",
  );
} catch (error) {
  await page.screenshot({
    path: "output/edrms-connectors/screenshots/failure.png",
    fullPage: true,
  });
  console.log("Visible dialogs:", await page.locator("[data-workspace-record-page]:visible").count());
  console.log(
    "Visible selects:",
    await page
      .locator("select:visible")
      .evaluateAll((els) =>
        els.map((el) => ({
          label: el.getAttribute("aria-label"),
          options: el.options.length,
        })),
      ),
  );
  throw error;
} finally {
  if (stationId) await api(`scanner-stations/${stationId}/`, "DELETE");
  if (clientId) await api(`integration-clients/${clientId}/`, "DELETE");
  await browser.close();
}
