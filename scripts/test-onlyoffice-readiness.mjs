import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';

const base = process.env.RECORDS_TEST_URL || 'http://127.0.0.1:5181';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const auth = JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH || 'output/edrms-ui-refactor/auth.json', 'utf8'));
const browser = await chromium.launch({ ...(process.env.RECORDS_TEST_BROWSER ? { executablePath: process.env.RECORDS_TEST_BROWSER } : { channel: 'chrome' }), headless: true });
const context = await browser.newContext({ ignoreHTTPSErrors: new URL(base).protocol === 'https:', viewport: { width: 1440, height: 900 } });
await context.addInitScript(token => localStorage.setItem('sl-erp-token', token), auth.token);
const page = await context.newPage();
try {
  let enabled = false;
  await page.route('**/api/records/onlyoffice/readiness/', route => route.fulfill({ json: {
    prerequisites: { document_server: enabled, jwt_secret: enabled, erp_https: enabled, callback_https: enabled },
    editing_enabled: enabled, editing_available: enabled,
  } }));
  await page.goto(`${base}/records/integrations`, { waitUntil: 'domcontentloaded', timeout: 90000 });
  await page.getByRole('link', { name: 'Self-hosted Office' }).click({ timeout: 30000 });
  await expect(page.getByText('Editing setup is incomplete.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Test server health' })).toBeDisabled();
  await expect(page.getByText('Document server HTTPS origin: Not configured')).toBeVisible();
  console.log('PASS administrator sees honest readiness and cannot test an unconfigured server');
  enabled = true;
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByText('Office editing: Enabled', { exact: true })).toBeVisible();
  await expect(page.getByText('Document server callback HTTPS origin: Configured', { exact: true })).toBeVisible();
  await expect(page.getByText('Editing is enabled.', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Test server health' })).toBeEnabled();
  console.log('PASS administrator sees enabled editing and configured callbacks; readiness responses mocked');
} finally { await browser.close(); }
