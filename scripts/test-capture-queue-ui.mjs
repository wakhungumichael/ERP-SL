import assert from 'node:assert/strict';
import { existsSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';

const base = process.env.RECORDS_TEST_URL || 'http://127.0.0.1:5193';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const files = [['artifacts/erp-ui/.capture-queue-review.html', 'scripts/fixtures/record-presentations.html.txt'], ['artifacts/erp-ui/.capture-queue-review.tsx', 'scripts/fixtures/record-presentations.tsx.txt']];
for (const [file] of files) assert.ok(!existsSync(file));
for (const [file, fixture] of files) writeFileSync(file, readFileSync(fixture, 'utf8').replaceAll('.record-presentations-review', '.capture-queue-review'));
let browser;
try {
  browser = await chromium.launch({channel: 'chrome', headless: true});
  const page = await browser.newPage({viewport: {width: 390, height: 900}});
  await page.route('https://fonts.googleapis.com/**', route => route.fulfill({body: '', contentType: 'text/css'}));
  await page.route('**/api/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/capture-queue-health/')) return route.fulfill({json: {waiting: true, needs_attention: true, partially_searchable: false}});
    if (url.pathname.endsWith('/capture-queue/')) {
      const status = url.searchParams.get('status');
      const later = url.searchParams.has('cursor');
      return route.fulfill({json: {results: [{id: later ? 2 : 1, number: 1, original_name: 'report.pdf', uploaded_at: '2026-12-10T00:00:00Z', document_id: later ? 66 : 65, document__reference: 'DOC/1', document__title: status === 'pending' ? 'Waiting document' : later ? 'Second document' : 'First document'}], has_more: !later, next_cursor: later ? null : 'next'}});
    }
    if (url.pathname.endsWith('/capture-health/')) return route.fulfill({json: {ocr_engine: 'ready', pdf_renderer: 'ready', languages: ['eng'], folder_aliases: []}});
    if (url.pathname.endsWith('/scanner-stations/')) return route.fulfill({json: []});
    return route.fulfill({json: {results: [], count: 0}});
  });
  await page.goto(base + '/.capture-queue-review.html?capture-queue=1&section=ocr');
  await expect(page.getByText('First document', {exact: true})).toBeVisible();
  await expect(page.getByRole('link', {name: 'Open document'})).toHaveAttribute('href', /\/records\/65\?return=/);
  await page.getByRole('button', {name: 'Next', exact: true}).click();
  await expect(page.getByText('Second document', {exact: true})).toBeVisible();
  await page.getByRole('button', {name: 'Previous', exact: true}).click();
  await expect(page.getByText('First document', {exact: true})).toBeVisible();
  await page.getByLabel('Preparation status').selectOption('pending');
  await expect(page.getByText('Waiting document', {exact: true})).toBeVisible();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  console.log('PASS capture queue status filters, paging, document link and mobile layout (synthetic API)');
} finally {
  await browser?.close();
  for (const [file] of files) if (existsSync(file)) unlinkSync(file);
}
