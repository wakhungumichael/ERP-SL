import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';
const base = process.env.RECORDS_TEST_URL || 'http://127.0.0.1:5181';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync('output/edrms-ui-refactor/auth.json', 'utf8'));
const browser = await chromium.launch({ channel: 'chrome', headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addInitScript(token => localStorage.setItem('sl-erp-token', token), auth.token);
const page = await context.newPage();
page.on('dialog', dialog => dialog.accept());
try {
  await page.goto(`${base}/records/home`, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.getByRole('link', { name: /Upload document/ }).click({ timeout: 30000 });
  const form = page.locator('[data-workspace-record-page]:visible');
  await expect(form).toBeVisible();
  await form.getByRole('button', { name: 'Create text document' }).click();
  await form.locator('input[name="title"]').fill('Test memo');
  await form.getByLabel('Document text').fill('A memo created inside SL-ERP');
  let upload = '';
  await page.route('**/api/records/documents/', async route => {
    if (route.request().method() !== 'POST') return route.continue();
    upload = route.request().postData() || '';
    await route.fulfill({ status: 400, contentType: 'application/json', body: '{"detail":"Test capture intercepted"}' });
  });
  await form.getByRole('button', { name: 'Save draft' }).click();
  await expect(form.getByText(/Test capture intercepted/).first()).toBeVisible();
  assert.match(upload, /filename="Test memo\.txt"/);
  assert.match(upload, /A memo created inside SL-ERP/);
  await page.route(`**/api/records/documents/${auth.document}/`, async route => {
    const response = await route.fetch();
    const document = await response.json();
    document.can_edit = true;
    document.record_status = 'draft';
    document.workflow_status = 'draft';
    document.legal_hold = false;
    document.checked_out_by = null;
    document.versions.find(version => version.number === document.current_version).original_name = 'memo.txt';
    await route.fulfill({ response, json: document });
  });
  let saved;
  await page.route(`**/api/records/documents/${auth.document}/text-editor/`, async route => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { content: 'Original', version: 1, revision: 1 } });
    saved = route.request().postDataJSON();
    return route.fulfill({ status: 201, json: { version: 2, unchanged: false } });
  });
  await page.goto(`${base}/records/${auth.document}`, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.getByRole('button', { name: 'Edit text', exact: true }).click({ timeout: 30000 });
  const editor = page.locator('[data-workspace-record-page]:visible');
  await expect(editor.getByLabel('Document text')).toHaveValue('Original');
  await editor.getByLabel('Document text').fill('Updated');
  await editor.getByLabel('Reason for changes').fill('Fix the memo');
  await editor.getByRole('button', { name: 'Save version' }).click();
  await expect.poll(() => saved).toBeTruthy();
  assert.equal(saved.content, 'Updated');
  assert.equal(saved.version, 1);
  assert.equal(saved.reason, 'Fix the memo');
  console.log('PASS text document capture and version editing');
} finally { await page.unrouteAll({ behavior: 'wait' }); await browser.close(); }
