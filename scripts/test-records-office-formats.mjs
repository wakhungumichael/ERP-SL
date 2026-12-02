/** Local native Office acceptance using explicitly supplied synthetic records. */
import assert from 'node:assert/strict';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { chromium, expect as baseExpect } from '@playwright/test';
const expect=baseExpect.configure({timeout:30000});
const base=process.env.RECORDS_TEST_URL || 'https://localhost:5174';
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const auth=JSON.parse(readFileSync(process.env.RECORDS_TEST_AUTH || '.local/onlyoffice/feature-auth.json','utf8'));
assert.ok(auth.documents?.csv && auth.documents?.xlsx && auth.documents?.pptx);
const browser=await chromium.launch({...(process.env.RECORDS_TEST_BROWSER ? {executablePath:process.env.RECORDS_TEST_BROWSER} : {channel:'chrome'}),headless:true});
const context=await browser.newContext({ignoreHTTPSErrors:new URL(base).protocol==='https:',viewport:{width:1600,height:1000}});
await context.addInitScript(token=>localStorage.setItem('sl-erp-token',token),auth.token);
const page=await context.newPage();
const errors=[];page.on('pageerror',error=>errors.push(error.message));
const headers={Authorization:`Token ${auth.token}`};
const record=async id=>{const response=await context.request.get(`${base}/api/records/documents/${id}/`,{headers});assert.equal(response.status(),200);return response.json();};
mkdirSync('output/records-office',{recursive:true});
async function surface(mode){
  const host=page.locator(`[data-office-mode=${mode}]`);
  await host.locator('iframe').waitFor({timeout:60000});
  const editor=host.frameLocator('iframe');
  await expect.poll(async()=>{
    const okay=editor.getByRole('button',{name:'OK',exact:true}).first();
    if(await okay.isVisible())await okay.click();
    return host.getAttribute('data-office-ready');
  },{timeout:60000}).toBe('true');
  return editor;
}
try {
  for(const suffix of (process.env.RECORDS_TEST_FORMATS || 'csv,xlsx,pptx').split(',')){
    const id=auth.documents[suffix];
    const before=await record(id);
    let viewConfig, editConfig;
    const response=async result=>{
      if(result.ok()&&result.url().includes(`/documents/${id}/`)){
        if(result.url().endsWith('/office-preview/'))viewConfig=(await result.json()).config;
        if(result.request().method()==='POST'&&result.url().endsWith('/onlyoffice/'))editConfig=(await result.json()).config;
      }
    };
    page.on('response',response);
    await page.goto(`${base}/records/${id}`,{waitUntil:'domcontentloaded'});
    await surface('view');
    assert.equal(viewConfig.documentType,suffix==='pptx'?'slide':'cell');
    await page.screenshot({path:`output/records-office/${suffix}-native-preview.png`});
    await page.getByRole('button',{name:'More document actions'}).click();
    await page.getByRole('button',{name:'Edit document',exact:true}).click();
    const editor=await surface('edit');
    assert.equal(editConfig.documentType,suffix==='pptx'?'slide':'cell');
    assert.equal(editConfig.editorConfig.customization.compactToolbar,false);
    await page.screenshot({path:`output/records-office/${suffix}-native-editor.png`});
    if(suffix!=='pptx'){
      const marker=`Saved ${suffix} ${Date.now()}`;
      const cell=editor.locator('#ce-cell-name');
      await cell.fill('C2');await cell.press('Enter');
      await page.keyboard.type(marker);await page.keyboard.press('Enter');
      await cell.fill('C2');await cell.press('Enter');
      const font=editor.locator('input[aria-label="Font"]');
      await expect(font).toBeVisible();
      if(suffix==='xlsx'){
        await font.fill('');await font.pressSequentially('Arial');await font.press('Enter');
        const confirm=editor.getByRole('button',{name:'Yes',exact:true});
        if(await confirm.isVisible())await confirm.click();
        await expect(font).toHaveValue('Arial');
      }
      await page.keyboard.press('Control+s');
      await expect(page.locator('[data-office-mode=edit]')).toHaveAttribute('data-office-saving','false');
      await page.screenshot({path:`output/records-office/${suffix}-edited-cell.png`});
      await page.getByRole('button',{name:'Close editor',exact:true}).click();
      await expect.poll(async()=>(await record(id)).current_version,{timeout:60000}).toBe(before.current_version+1);
      const saved=await record(id);
      assert.equal(saved.checked_out_by,null);
      assert.equal(saved.versions.find(version=>version.number===before.current_version).sha256,before.versions.find(version=>version.number===before.current_version).sha256);
      const comparison=await context.request.get(`${base}/api/records/documents/${id}/compare/?before=${before.current_version}&after=${saved.current_version}`,{headers});
      assert.equal(comparison.status(),200);
      assert.ok(JSON.stringify((await comparison.json()).changes).includes(marker),'Saved content contains the edited cell');
      const latest=saved.versions.find(version=>version.number===saved.current_version);
      const download=await context.request.get(new URL(latest.download_url,base).href,{headers});
      assert.equal(download.status(),200);
      writeFileSync(`.local/onlyoffice/${suffix}-saved.${latest.original_name.split('.').pop()}`,await download.body());
      console.log(`PASS: ${suffix} cell edit saved as version ${saved.current_version}, with the original preserved and checkout released.`);
    } else await page.getByRole('button',{name:'Close editor',exact:true}).click();
    page.off('response',response);
    console.log(`PASS: ${suffix} opens in the native viewer and editor with the full toolbar.`);
  }
  assert.deepEqual(errors,[]);
} catch(error){
  await page.screenshot({path:'output/records-office/formats-failure.png'});
  throw error;
} finally { await browser.close(); }
