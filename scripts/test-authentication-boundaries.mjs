import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';

const base=process.env.RECORDS_TEST_URL || 'https://localhost:5174';
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({...(process.env.RECORDS_TEST_BROWSER ? {executablePath:process.env.RECORDS_TEST_BROWSER} : {channel:'chrome'}),headless:true});
const options={ignoreHTTPSErrors:new URL(base).protocol==='https:',viewport:{width:1440,height:1000}};
const source=readFileSync('artifacts/erp-ui/src/App.tsx','utf8');
const paths=[...new Set([...source.matchAll(/<Route path="([^"]+)"/g)].map(m=>m[1]))]
  .filter(path=>path!=='/'&&!/^\/(login|landing|privacy|documents\/scan)(\/|$)/.test(path))
  .map(path=>path.replace(/:[\w]+/g,'1'));
const context=await browser.newContext(options);
const page=await context.newPage();
page.on('pageerror',error=>console.log('PAGE ERROR:',error.message));
const privateRequests=[];
page.on('request',request=>{
  const path=new URL(request.url()).pathname;
  if(path.startsWith('/api/')&&!path.startsWith('/api/platform/public/')&&path!=='/api/platform/industries/') privateRequests.push(path);
});
try {
  for(let index=0;index<paths.length;index++) {
    if(index===0 || paths[index].split('/')[1]!==paths[index-1].split('/')[1]) {
      await page.goto(base+paths[index],{waitUntil:'domcontentloaded'});
    } else {
      await page.evaluate(path=>{ history.pushState(null,'',path); window.dispatchEvent(new PopStateEvent('popstate')); },paths[index]);
    }
    await expect(page).toHaveURL(/\/login(?:\/[^?]+)?(?:\?|$)/,{timeout:30000});
    assert.equal(await page.locator('[data-workspace-outlet]').count(),0);
    if((index+1)%25===0) console.log(`Checked ${index+1}/${paths.length} private page routes`);
  }
  assert.deepEqual(privateRequests,[],'Private pages must not mount or fetch before authentication');
  console.log(`PASS: all ${paths.length} private page routes redirect anonymous browsers before mounting the workspace.`);

  const stale=await browser.newContext(options);
  await stale.addInitScript(()=>{
    if (window.location.pathname.startsWith('/login')) return;
    localStorage.setItem('sl-erp-token','invalid-expired-token');
    localStorage.setItem('sl-erp-user',JSON.stringify({id:8,is_superuser:true,permissions:['SL_Records.view_document']}));
  });
  const stalePage=await stale.newPage();
  const stalePrivate=[];
  stalePage.on('request',r=>{const p=new URL(r.url()).pathname;if(p.startsWith('/api/records/'))stalePrivate.push(p);});
  await stalePage.goto(base+'/records');
  await expect(stalePage).toHaveURL(/\/login(?:\/[^?]+)?(?:\?|$)/);
  assert.equal(await stalePage.locator('[data-workspace-outlet]').count(),0);
  assert.deepEqual(stalePrivate,[]);
  assert.equal(await stalePage.evaluate(()=>localStorage.getItem('sl-erp-token')),null);
  console.log('PASS: expired token and forged cached profile cannot mount a private page.');
  await stale.close();

  const unavailable=await browser.newContext(options);
  await unavailable.addInitScript(()=>localStorage.setItem('sl-erp-token','unverified-token'));
  await unavailable.route('**/api/platform/auth/me/',route=>route.fulfill({status:503,json:{detail:'Unavailable'}}));
  const unavailablePage=await unavailable.newPage();
  await unavailablePage.goto(base+'/records');
  await expect(unavailablePage.getByText('Your session could not be verified.',{exact:false})).toBeVisible();
  assert.equal(await unavailablePage.locator('[data-workspace-outlet]').count(),0);
  console.log('PASS: unavailable identity service fails closed.');
  await unavailable.close();

  for(const path of ['/','/landing/apps','/privacy','/documents/scan/invalid-test-token']) {
    await page.goto(base+path,{waitUntil:'domcontentloaded'});
    assert.ok(!new URL(page.url()).pathname.startsWith('/login'));
  }
  console.log('PASS: public pages and signed document entry points remain reachable.');

  if(process.env.RECORDS_TEST_AUTH) {
    const auth=JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH,'utf8'));
    const signed=await browser.newContext(options);
    await signed.addInitScript(token=>localStorage.setItem('sl-erp-token',token),auth.token);
    const document=await signed.newPage();
    await document.goto(`${base}/records/${auth.document}`);
    await document.getByRole('button',{name:'More document actions'}).click();
    await document.getByRole('button',{name:'Edit document',exact:true}).click();
    await document.locator('[data-office-mode=edit][data-office-ready=true]').waitFor({timeout:60000});
    assert.ok(document.frames().some(frame=>frame.url().includes('/documenteditor/')));
    assert.equal(await document.getByText('I authorize a private working copy',{exact:false}).count(),0);
    await document.getByRole('button',{name:'Close editor',exact:true}).click();
    console.log('PASS: Edit document opens the real self-hosted Office editor, without Microsoft consent.');
    const other=await signed.newPage();
    await other.goto(base+'/records');
    await expect(other.locator('[data-workspace-outlet]')).toBeVisible();
    await other.evaluate(()=>localStorage.removeItem('sl-erp-token'));
    await expect(document).toHaveURL(/\/login(?:\/[^?]+)?(?:\?|$)/);
    assert.equal(await document.locator('[data-workspace-outlet]').count(),0);
    console.log('PASS: signing out in another browser tab removes the protected workspace.');
    await signed.close();
  }
} finally { await browser.close(); }
