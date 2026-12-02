import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';

// Exercise preview failure/retry without allocating an editing session or
// changing a stored file. The Office API stub emits documented lifecycle events.
const auth = JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH, 'utf8'));
const base = process.env.RECORDS_TEST_URL || 'https://localhost:5174';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const browser = await chromium.launch({
  ...(process.env.RECORDS_TEST_BROWSER ? { executablePath: process.env.RECORDS_TEST_BROWSER } : { channel: 'chrome' }),
  headless: true,
});
try {
  const context = await browser.newContext({ ignoreHTTPSErrors: new URL(base).protocol === 'https:' });
  await context.addInitScript(token => localStorage.setItem('sl-erp-token', token), auth.token);
  const page = await context.newPage();
  await page.route('**/web-apps/apps/api/documents/api.js', route => route.fulfill({
    contentType: 'text/javascript',
    body: `window.officeTestInstances = [];
      window.DocsAPI = { DocEditor: function(id, config) {
        const instance = { events: config.events, destroyed: false };
        window.officeTestInstances.push(instance);
        const frame = document.createElement('iframe');
        frame.title = 'Office lifecycle test';
        document.getElementById(id).replaceWith(frame);
        queueMicrotask(() => config.events.onDocumentReady());
        this.destroyEditor = () => { instance.destroyed = true; frame.remove(); };
      }};`,
  }));
  const getRecord = async () => {
    const response = await context.request.get(`${base}/api/records/documents/${auth.document}/`, {
      headers: { Authorization: `Token ${auth.token}` },
    });
    assert.equal(response.status(), 200);
    return response.json();
  };
  const before = await getRecord();
  let previewRequests = 0;
  let editRequests = 0;
  page.on('request', request => {
    if (request.url().endsWith('/office-preview/')) previewRequests++;
    if (request.method() === 'POST' && request.url().endsWith('/onlyoffice/')) editRequests++;
  });
  await page.goto(`${base}/records/${auth.document}`, { waitUntil: 'domcontentloaded' });
  const ready = page.locator('[data-office-mode=view][data-office-ready=true]');
  await expect(ready).toBeVisible({ timeout: 30000 });
  await page.evaluate(() => window.officeTestInstances.at(-1).events.onError({ data: { errorCode: -3 } }));
  const retry = page.getByRole('button', { name: 'Retry Office preview', exact: true });
  await expect(retry).toBeVisible();
  const message = await retry.locator('..').innerText();
  assert.match(message, /ONLYOFFICE -3/);
  assert.doesNotMatch(message, /changes.*saved/i);
  assert.ok(await page.evaluate(() => window.officeTestInstances.at(-1).destroyed));
  const requestsBeforeRetry = previewRequests;
  await retry.click();
  await expect(ready).toBeVisible();
  assert.ok(previewRequests > requestsBeforeRetry);
  // A closed viewer must not replace the recovered preview with its old error.
  await page.evaluate(() => {
    const closed = window.officeTestInstances.find(instance => instance.destroyed);
    closed.events.onError({ data: { errorCode: -1 } });
    closed.events.onDocumentStateChange({ data: true });
  });
  await expect(ready).toBeVisible();
  await expect(retry).toHaveCount(0);
  const after = await getRecord();
  assert.equal(after.current_version, before.current_version);
  assert.equal(after.checked_out_by, before.checked_out_by);
  assert.equal(editRequests, 0);
  console.log('PASS: preview reports the Office error code, retries with fresh configuration, ignores closed-viewer errors and leaves saved records unchanged.');
} finally {
  await browser.close();
}
