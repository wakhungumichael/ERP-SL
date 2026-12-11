import fs from 'node:fs';
import assert from 'node:assert/strict';
import { chromium, expect } from '@playwright/test';

const origin = process.env.UI_TEST_URL || 'http://127.0.0.1:5194';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(origin).hostname));
const output = 'output/weighbridge-pricing-review';
fs.mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, ...(process.env.UI_TEST_BROWSER ? { channel: process.env.UI_TEST_BROWSER } : {}) });
const context = await browser.newContext({ viewport: { width: 1366, height: 768 } });
const profile = { id: 1, username: 'review.admin', organization_id: 1, tenant_id: 1,
  organization_code: 'demo', organization_name: 'Demo', branch_id: 1, is_superuser: false,
  is_tenant_admin: true, active_role: 'tenant_admin', permissions: [], memberships: [] };
const requests = [], errors = [];
const discount = { id: 99, kind: 'vehicle', customer_name: 'Test Customer', vehicle_type_name: '10 Wheeler', charge: '500.00' };
let discounts = [discount];
await context.addInitScript(profile => {
  localStorage.setItem('sl-erp-token', 'local-test-only');
  localStorage.setItem('sl-erp-user', JSON.stringify(profile));
  localStorage.setItem('sl-erp-last-activity', String(Date.now()));
  // A previous preference should be retained with Vehicle Type added once.
  localStorage.setItem('sl-erp-tx-columns', JSON.stringify(['id', 'vehicle_plate', 'customer_name', 'charge']));
}, profile);
await context.route('https://fonts.googleapis.com/**', route => route.fulfill({ contentType: 'text/css', body: '' }));
await context.route('**/api/**', async route => {
  const request = route.request(), url = new URL(request.url()), path = url.pathname;
  requests.push({ path, method: request.method(), query: Object.fromEntries(url.searchParams), body: request.postData() });
  let data = { results: [], count: 0, data: {} }, status = 200;
  if (path.endsWith('/auth/me/')) data = profile;
  else if (path.includes('/workspace/navigation/')) data = { active_module_slugs: ['platform-core', 'weighbridge'], sections: [{ key: 'weighbridge', title: 'Weighbridge', items: [{ key: 'transactions', title: 'Transactions', path: '/weighbridge/transactions' }] }] };
  else if (path.endsWith('/tenants/self/')) data = { data: { id: 1, name: 'Demo', code: 'demo', timezone: 'Africa/Nairobi' } };
  else if (path.includes('/tenants/1/settings/')) data = { data: { workspace_name: 'Demo', session_timeout_minutes: 30 } };
  else if (path.endsWith('/transactions/')) data = { results: [{ id: 9319, vehicle_plate: 'TEST 123', vehicle_type_name: '10 Wheeler', customer_name: 'Test Customer', charge: '500.00', status: 'Completed', payment_status: 'Paid' }], count: 1 };
  else if (path.endsWith('/discounts/legacy/')) {
    if (request.method() === 'POST') {
      const applied = request.postData().includes('\r\ntrue\r\n');
      data = { applied, count: 1, rows: [{ customer_name: 'Imported Customer', vehicle_type_name: '10 Wheeler', charge: '450.00' }] };
    } else data = discounts;
  } else if (path.endsWith('/discounts/legacy/vehicle/99/')) {
    if (request.method() === 'PATCH') discounts = [{ ...discount, charge: request.postDataJSON().charge }];
    if (request.method() === 'DELETE') { discounts = []; status = 204; }
    data = {};
  } else if (path.includes('/branches/')) data = { results: [{ id: 1, name: 'Main' }] };
  await route.fulfill({ status, contentType: 'application/json', body: status === 204 ? '' : JSON.stringify(data) });
});
const page = await context.newPage();
page.on('pageerror', error => errors.push(error.message));
try {
  await page.goto(origin + '/weighbridge/transactions', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('button', { name: 'Sort by Vehicle Type', exact: true })).toBeVisible();
  await expect(page.locator('aside').getByRole('link', { name: 'Organization Settings', exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '10 Wheeler', exact: true })).toBeVisible();
  await page.getByRole('textbox', { name: 'Filter Vehicle Type contains', exact: true }).fill('10 Wheel');
  await page.getByRole('spinbutton', { name: 'Filter Charge minimum', exact: true }).fill('500');
  await page.getByRole('button', { name: 'Sort by Charge', exact: true }).click();
  await expect.poll(() => requests.some(row => row.path.endsWith('/transactions/') && row.query['column.vehicle_type_name.icontains'] === '10 Wheel' && row.query['column.charge.gte'] === '500' && row.query.ordering === 'charge')).toBe(true);
  await page.getByRole('button', { name: 'Sort by Charge', exact: true }).click();
  await expect.poll(() => requests.some(row => row.query.ordering === '-charge')).toBe(true);
  await page.screenshot({ path: `${output}/transactions.png` });

  await page.goto(origin + '/weighbridge/settings?tab=discounts', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'Legacy customer discounts', exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Test Customer', exact: true })).toBeVisible();
  await expect(page.getByRole('cell', { name: '500.00', exact: true })).toBeVisible();
  await page.screenshot({ path: `${output}/legacy-discounts.png` });
  await page.getByRole('button', { name: 'Edit', exact: true }).click();
  await page.getByLabel('Charge (KES)', { exact: true }).fill('800');
  await page.getByRole('button', { name: 'Save charge', exact: true }).click();
  await expect(page.getByRole('cell', { name: '800', exact: true })).toBeVisible();
  await page.locator('#discount-file').setInputFiles({ name: 'discounts.csv', mimeType: 'text/csv', buffer: Buffer.from('customer_name,vehicle_type,discounted_charge\nImported Customer,10 Wheeler,450\n') });
  await page.getByRole('button', { name: 'Preview import', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Review 1 discounts', exact: true })).toBeVisible();
  await page.screenshot({ path: `${output}/import-preview.png` });
  await page.getByRole('button', { name: 'Apply 1 discounts', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Review 1 discounts', exact: true })).toHaveCount(0);
  assert.equal(requests.filter(row => row.path.endsWith('/discounts/legacy/') && row.method === 'POST').length, 2);
  await page.getByRole('button', { name: 'Remove', exact: true }).click();
  await page.getByRole('button', { name: 'Remove discount', exact: true }).click();
  await expect(page.getByText('No matching legacy discounts.', { exact: true })).toBeVisible();
  await page.screenshot({ path: `${output}/discounts.png` });
  assert.deepEqual(errors, []);
  console.log('PASS: Vehicle Type default and saved-column migration; combined filters; ascending/descending sort; legacy visibility, edit/remove, import preview/apply; organization administrator settings link with an old server menu; no browser errors. API writes were mocked.');
} finally { await context.close(); await browser.close(); }
