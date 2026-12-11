import assert from 'node:assert/strict';
import { existsSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';

const base = process.env.UI_TEST_URL || 'http://127.0.0.1:5193';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const html = 'artifacts/erp-ui/.navigation-review.html';
const entry = 'artifacts/erp-ui/.navigation-review.tsx';
assert.ok(!existsSync(html) && !existsSync(entry));
writeFileSync(html, '<div id="root"></div><script type="module" src="/.navigation-review.tsx"></script>');
writeFileSync(entry, readFileSync('scripts/fixtures/workspace-navigation.tsx.txt'));
let browser;
try {
  browser = await chromium.launch({channel: 'chrome', headless: true});
  const page = await browser.newPage();
  const path = page.locator('[data-testid="path"]:visible');
  const draft = page.locator('input[aria-label="Draft"]:visible');
  await page.goto(base + '/.navigation-review.html');
  await page.getByRole('button', {name: 'Open organization'}).click();
  await page.getByRole('button', {name: 'Open documents'}).click();
  await draft.fill('Unfinished document');
  await page.getByRole('button', {name: 'Configure signatures'}).click();
  await expect(path).toHaveText('/platform/organization-settings?section=digital-signatures');
  await page.getByRole('button', {name: 'Select /records', exact: true}).click();
  await expect(draft).toHaveValue('Unfinished document');
  await page.getByRole('button', {name: 'Configure signatures'}).click();
  await draft.fill('Unfinished settings');
  page.once('dialog', dialog => dialog.dismiss());
  await page.getByRole('button', {name: 'Company section'}).click();
  await expect(path).toHaveText('/platform/organization-settings?section=digital-signatures');
  await expect(draft).toHaveValue('Unfinished settings');
  await page.getByRole('button', {name: 'Select /records', exact: true}).click();
  await page.getByRole('button', {name: 'Company section'}).click();
  await expect(path).toHaveText('/platform/organization-settings?section=company');
  await page.getByRole('button', {name: 'Select /platform/organization-settings', exact: true}).click();
  await expect(draft).toHaveValue('Unfinished settings');
  console.log('PASS exact cross-tab destination, returning to draft, and unsaved section warning');
} finally {
  await browser?.close();
  if (existsSync(html)) unlinkSync(html);
  if (existsSync(entry)) unlinkSync(entry);
}
