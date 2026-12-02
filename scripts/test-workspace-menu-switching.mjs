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
const sidebar = page.locator('aside').filter({ has: page.locator('a[href="/records/home"]') }).first();
const menu = path => sidebar.locator(`a[href="${path}"]`);
try {
  await page.goto(`${base}/records/home`, { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'My workspace', exact: true })).toBeVisible({ timeout: 30000 });
  await page.getByRole('link', { name: /Upload document/ }).click();
  const form = page.locator('[data-workspace-record-page]:visible');
  await expect(form).toBeVisible();
  await form.locator('input[name="title"]').fill('Unfinished navigation test');
  await expect(menu('/records/home')).toHaveAttribute('aria-current', 'page');
  await expect(menu('/records')).not.toHaveAttribute('aria-current', 'page');

  await menu('/records').click();
  await expect(menu('/records')).toHaveAttribute('aria-current', 'page');
  await expect(form).toHaveCount(0);
  await menu('/records/home').click();
  await expect(menu('/records/home')).toHaveAttribute('aria-current', 'page');
  await expect(form).toBeVisible();
  await expect(form.locator('input[name="title"]')).toHaveValue('Unfinished navigation test');
  await menu('/records/registry').click();
  await expect(menu('/records/registry')).toHaveAttribute('aria-current', 'page');
  await page.getByRole('tab', { name: /^My workspace/ }).click();
  await expect(menu('/records/home')).toHaveAttribute('aria-current', 'page');
  await expect(form).toBeVisible();
  console.log('PASS workspace, repository and registry menu selection with an open document form');
} finally {
  await browser.close();
}
