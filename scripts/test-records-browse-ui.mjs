import assert from 'node:assert/strict';
import { existsSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';

const base = process.env.RECORDS_TEST_URL || 'http://127.0.0.1:5193';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const entries = [
  ['artifacts/erp-ui/.records-browse-test.html', 'scripts/fixtures/record-presentations.html.txt'],
  ['artifacts/erp-ui/.records-browse-test.tsx', 'scripts/fixtures/records-browse.tsx.txt'],
];
for (const [target] of entries) assert.ok(!existsSync(target), `Temporary entry exists: ${target}`);
const html = readFileSync(entries[0][1], 'utf8').replace('.record-presentations-review.tsx', '.records-browse-test.tsx');
writeFileSync(entries[0][0], html);
writeFileSync(entries[1][0], readFileSync(entries[1][1]));
process.once('exit', () => { for (const [target] of entries) if (existsSync(target)) unlinkSync(target); });
const browser = await chromium.launch({channel:'chrome', headless:true});
try {
  const page = await browser.newPage({viewport:{width:390,height:844}});
  await page.route('**/records/browse**', async route => route.request().isNavigationRequest() ? route.fulfill({response: await route.fetch({url: `${base}/.records-browse-test.html`})}) : route.continue());
  const calls = [];
  await page.route('**/api/records/documents/browse/**', route => {
    const url = new URL(route.request().url()); calls.push(url.searchParams.toString());
    const second = url.searchParams.has('cursor');
    return route.fulfill({json:{results:[{id:second ? 2 : 1,title:second ? 'Second document' : 'First document',reference:'DOC-1',record_status:'draft',created_at:'2026-12-01T00:00:00Z'}],has_more:!second,next_cursor:second ? null : 'signed-token'}});
  });
  await page.goto(`${base}/.records-browse-test.html`);
  await expect(page.getByText('First document')).toBeVisible();
  assert.ok((await page.getByRole('link',{name:'First document'}).getAttribute('href')).includes('return=%2Frecords%2Fbrowse'));
  await expect(page.getByRole('button',{name:'Previous',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Next',exact:true}).click();
  await expect(page.getByText('Second document')).toBeVisible();
  assert.ok(calls.some(call => new URLSearchParams(call).get('cursor') === 'signed-token'));
  await page.reload();
  await expect(page.getByText('Second document')).toBeVisible();
  await page.getByRole('button',{name:'Previous',exact:true}).click();
  await expect(page.getByText('First document')).toBeVisible();
  await page.getByRole('button',{name:'Next',exact:true}).click();
  await expect(page.getByText('Second document')).toBeVisible();
  await page.getByRole('combobox',{name:'Record status'}).selectOption('record');
  await expect(page.getByText('First document')).toBeVisible();
  const latest = new URLSearchParams(calls.at(-1));
  assert.equal(latest.get('record_status'), 'record');
  assert.equal(latest.has('cursor'), false);
  await page.getByLabel('Search documents').fill('contract');
  await page.getByRole('button',{name:'Search',exact:true}).click();
  await expect.poll(() => new URLSearchParams(calls.at(-1)).get('q')).toBe('contract');
  await expect(page.getByRole('button',{name:'Previous',exact:true})).toBeDisabled();
  await expect(page.getByText(/indexed file text/)).toBeVisible();
  console.log('PASS: bounded browsing, previous and next, reload, filter reset and search at mobile width (mock API).');
} finally { await browser.close(); }
