import assert from 'node:assert/strict';
import { readFileSync, mkdirSync } from 'node:fs';
import { chromium, expect as baseExpect } from '@playwright/test';
const expect=baseExpect.configure({timeout:30000});
// Use a synthetic local record for the view/edit switch acceptance check.
const auth=JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH || 'output/edrms-ui-refactor/auth.json','utf8'));
const base=process.env.RECORDS_TEST_URL || 'https://localhost:5174';
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const browser=await chromium.launch({...(process.env.RECORDS_TEST_BROWSER ? {executablePath:process.env.RECORDS_TEST_BROWSER} : {channel:'chrome'}),headless:true});
const context=await browser.newContext({ignoreHTTPSErrors:new URL(base).protocol==='https:',viewport:{width:1600,height:1000}});
await context.addInitScript(token=>localStorage.setItem('sl-erp-token',token),auth.token);
const page=await context.newPage();
const sessionRequests=[];
const legacyPreviews=[];
let config;
page.on('request',r=>{
  if(r.method()==='POST'&&r.url().endsWith(`/documents/${auth.document}/onlyoffice/`))sessionRequests.push(r.url());
  if(r.url().includes(`/documents/${auth.document}/versions/`)&&r.url().endsWith('/preview/'))legacyPreviews.push(r.url());
});
page.on('response',async r=>{if(r.url().endsWith('/office-preview/')&&r.ok())config=(await r.json()).config;});
const document=async()=>{
  const r=await context.request.get(`${base}/api/records/documents/${auth.document}/`,{headers:{Authorization:`Token ${auth.token}`}});
  assert.equal(r.status(),200); return r.json();
};
try {
  const before=await document();
  await page.goto(`${base}/records/${auth.document}`,{waitUntil:'domcontentloaded'});
  await page.locator('[data-office-mode=view][data-office-ready=true]').waitFor({timeout:60000});
  assert.equal(config.editorConfig.mode,'view');
  assert.equal(config.document.permissions.edit,false);
  assert.ok(!config.editorConfig.callbackUrl);
  assert.deepEqual(sessionRequests,[]);
  assert.deepEqual(legacyPreviews,[]);
  const surface=page.locator('[data-document-surface]').filter({has:page.locator('[data-office-mode=view]')});
  await expect(surface.locator('[data-document-watermark]')).toBeVisible();
  assert.ok(await surface.locator('[data-document-watermark]').textContent());
  await surface.getByRole('button',{name:'Fullscreen',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>!!window.document.fullscreenElement?.hasAttribute('data-document-surface'))).toBe(true);
  await expect(surface.locator('[data-document-watermark]')).toBeVisible();
  const frame=surface.locator('iframe');
  assert.equal(await frame.getAttribute('allowfullscreen'),null);
  assert.ok((await frame.getAttribute('allow')).includes("fullscreen 'none'"));
  mkdirSync('output/records-office',{recursive:true});
  await page.screenshot({path:'output/records-office/word-fullscreen-watermark.png'});
  await surface.getByRole('button',{name:'Exit fullscreen',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>window.document.fullscreenElement===null)).toBe(true);
  console.log('PASS: fullscreen includes a visible viewer/time watermark and has a working exit control.');
  const after=await document();
  assert.equal(after.current_version,before.current_version);
  assert.equal(after.checked_out_by,before.checked_out_by);
  assert.equal(after.versions.length,before.versions.length);
  mkdirSync('output/records-office',{recursive:true});
  await page.screenshot({path:'output/records-office/word-readonly-preview.png'});
  console.log('PASS: real read-only Word viewer renders without legacy text preview, checkout, edit session, callback or new version.');
  await page.getByRole('button',{name:'More document actions'}).click();
  await page.getByRole('button',{name:'Edit document',exact:true}).click();
  await page.locator('[data-office-mode=edit][data-office-ready=true]').waitFor({timeout:60000});
  const editSurface=page.locator('[data-document-surface]').filter({has:page.locator('[data-office-mode=edit]')});
  await editSurface.getByRole('button',{name:'Fullscreen',exact:true}).click();
  await expect(editSurface.locator('[data-document-watermark]')).toBeVisible();
  await editSurface.getByRole('button',{name:'Exit fullscreen',exact:true}).click();
  await page.getByRole('button',{name:'Close editor',exact:true}).click();
  await expect(page.locator('[data-office-mode=view][data-office-ready=true]')).toBeVisible();
  console.log('PASS: the same document switches between read-only viewing and the self-hosted editor.');
  if(before.versions.length>1){
    await page.getByRole('tab',{name:'History',exact:true}).click();
    // Opening/closing an editor also records activity; the last upload can be on an older page.
    for(let index=0;index<50 && await page.getByRole('button',{name:'View content changes',exact:true}).count()===0;index++){
      const next=page.getByRole('button',{name:'Next history page'});
      if(!await next.isEnabled())break;
      await next.click();
    }
    await page.getByRole('button',{name:'View content changes',exact:true}).first().click();
    await expect(page.getByRole('heading',{name:'Saved document content changes'})).toBeVisible();
    await expect(page.getByRole('region',{name:'Selected text change'})).toBeVisible();
    await expect(page.locator('.records-comparison-change ins, .records-comparison-change del').first()).toBeVisible();
    await page.screenshot({path:'output/records-office/history-content-changes.png'});
    console.log('PASS: History opens saved-version content changes with highlighted words.');
  }
  // Exercise both PDF surfaces with a local fixture; no saved document is changed.
  const stream='BT /F1 18 Tf 72 720 Td (Document viewer acceptance) Tj ET';
  const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  let source='%PDF-1.4\n';const offsets=[0];
  for(const [index,object] of objects.entries()){offsets.push(source.length);source+=`${index+1} 0 obj\n${object}\nendobj\n`;}
  const xref=source.length;
  source+=`xref\n0 6\n0000000000 65535 f \n${offsets.slice(1).map(value=>String(value).padStart(10,'0')+' 00000 n \n').join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF`;
  const pdf=Buffer.from(source);
  await page.route(`**/api/records/documents/${auth.document}/`,route=>route.fulfill({json:{...before,
    versions:before.versions.map(v=>({...v,original_name:'acceptance.pdf',content_type:'application/pdf'}))}}));
  await page.route(`**/api/records/documents/${auth.document}/versions/*/preview/`,route=>route.fulfill({body:pdf,contentType:'application/pdf',headers:{'X-Records-Preview-Kind':'pdf'}}));
  await page.route(`**/api/records/documents/${auth.document}/versions/*/download/`,route=>route.fulfill({body:pdf,contentType:'application/pdf'}));
  await page.goto(`${base}/records/${auth.document}?tab=versions`,{waitUntil:'domcontentloaded'});
  await expect(page.locator('canvas[data-rendered-page]').first()).toBeVisible();
  const pdfSurface=page.locator('[data-document-surface]').filter({has:page.locator('canvas[data-rendered-page]')}).first();
  await pdfSurface.getByRole('button',{name:'Fullscreen',exact:true}).click();
  await expect(pdfSurface.locator('[data-document-watermark]')).toBeVisible();
  await pdfSurface.getByRole('button',{name:'Exit fullscreen',exact:true}).click();
  await page.getByRole('button',{name:'Preview PDF',exact:true}).first().click();
  const fullPdf=page.locator('[data-workspace-record-page]:visible');
  await expect(fullPdf.locator('canvas[data-rendered-page]')).toBeVisible();
  await fullPdf.getByRole('button',{name:'Fullscreen',exact:true}).click();
  await expect(fullPdf.locator('[data-document-watermark]')).toBeVisible();
  await fullPdf.getByRole('button',{name:'Exit fullscreen',exact:true}).click();
  console.log('PASS: inline and full PDF previews retain fullscreen, rendering and watermarks.');
} catch(error){
  console.log('Current viewer:',await page.getByRole('region',{name:'Current file',exact:true}).innerText().catch(()=>''));
  await page.screenshot({path:'output/records-office/viewer-failure.png'});
  throw error;
} finally {await browser.close();}
