/** Local acceptance: real admin policy persistence and signed editor configuration. */
import assert from 'node:assert/strict';
import { readFileSync, mkdirSync } from 'node:fs';
import { chromium, expect as baseExpect } from '@playwright/test';
const expect=baseExpect.configure({timeout:30000});
const base=process.env.RECORDS_TEST_URL || 'https://localhost:5174';
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const auth=JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH || 'output/edrms-ui-refactor/auth.json','utf8'));
const browser=await chromium.launch({...(process.env.RECORDS_TEST_BROWSER ? {executablePath:process.env.RECORDS_TEST_BROWSER} : {channel:'chrome'}),headless:true});
const context=await browser.newContext({ignoreHTTPSErrors:new URL(base).protocol==='https:',viewport:{width:1600,height:1000}});
await context.addInitScript(token=>localStorage.setItem('sl-erp-token',token),auth.token);
const page=await context.newPage();
const errors=[];page.on('pageerror',error=>errors.push(error.message));
let config;
page.on('response',async response=>{if(response.url().endsWith(`/documents/${auth.document}/onlyoffice/`)&&response.request().method()==='POST'&&response.ok())config=(await response.json()).config;});
const headers={Authorization:`Token ${auth.token}`};
try {
  await page.goto(`${base}/records/configuration`,{waitUntil:'domcontentloaded'});
  await page.getByRole('link',{name:/^Office editing/}).click();
  const tracking=page.getByRole('checkbox',{name:'Automatically track Word changes'});
  await expect(tracking).toBeChecked();
  await tracking.uncheck();
  await page.getByRole('button',{name:'Save settings',exact:true}).click();
  await expect(page.getByRole('status').filter({hasText:'Office settings saved.'})).toBeVisible();
  await page.reload();
  await expect(tracking).not.toBeChecked();
  await tracking.check();
  await page.getByRole('button',{name:'Save settings',exact:true}).click();
  await expect(page.getByRole('status').filter({hasText:'Office settings saved.'})).toBeVisible();
  mkdirSync('output/records-office',{recursive:true});
  await page.screenshot({path:'output/records-office/office-admin-policy.png'});
  console.log('PASS: the admin setting saves, survives reload and is enabled.');
  await page.goto(`${base}/records/${auth.document}`,{waitUntil:'domcontentloaded'});
  await page.locator('[data-office-mode=view][data-office-ready=true]').waitFor({timeout:60000});
  await page.getByRole('button',{name:'More document actions'}).click();
  await page.getByRole('button',{name:'Edit document',exact:true}).click();
  await page.locator('[data-office-mode=edit][data-office-ready=true]').waitFor({timeout:60000});
  assert.equal(config.editorConfig.customization.review.trackChanges,true);
  await expect(page.getByText(/For changes marked with their authors/)).toHaveCount(0);
  await expect(page.getByText(/Wait for All changes saved/)).toHaveCount(0);
  const editor=page.locator('[data-office-mode=edit]').frameLocator('iframe');
  await expect(editor.getByText('Reviewing',{exact:true}).first()).toBeVisible();
  await page.screenshot({path:'output/records-office/office-automatic-tracking.png'});
  await page.getByRole('button',{name:'Close editor',exact:true}).click();
  assert.deepEqual(errors,[]);
  console.log('PASS: a real Word session receives automatic tracking with the instructional paragraphs removed.');
} finally {
  // This acceptance run must leave the user-requested default enabled.
  await context.request.post(`${base}/api/records/office/settings/`,{headers,data:{auto_track_changes:true}});
  await browser.close();
}
