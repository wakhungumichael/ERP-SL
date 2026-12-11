import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY='1';
const base=process.env.RECORDS_TEST_URL||'http://127.0.0.1:5193';
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const entries=[['artifacts/erp-ui/.signature-review.html','scripts/fixtures/record-presentations.html.txt'],['artifacts/erp-ui/.signature-review.tsx','scripts/fixtures/record-presentations.tsx.txt']];
for(const [file] of entries)assert.ok(!existsSync(file));
for(const [file,fixture] of entries)writeFileSync(file,readFileSync(fixture,'utf8').replaceAll('.record-presentations-review','.signature-review'));
process.once('exit',()=>{for(const [file]of entries)if(existsSync(file))unlinkSync(file);});
const dir='output/metrix-update-onboarding/compact-record-presentations';mkdirSync(dir,{recursive:true});
let enabled=false, ready=false, permitted=true, saves=0, creates=0, signs=0;
const request={id:'11111111-1111-4111-8111-111111111111',title:'Contract for signature',reason:'Authorize execution',status:'pending',requested_by_name:'Document editor',assigned_to_name:'Authorized signer',created_at:'2026-12-05T10:00:00Z',signed_at:null,can_sign:true,can_cancel:false,source_module:'records',source_id:'65',source_version:1,signed_record_version:null,verification:{},response_note:''};
const browser=await chromium.launch({channel:'chrome',headless:true});
let page;
try{
  page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.route('https://fonts.googleapis.com/**',r=>r.fulfill({body:'',contentType:'text/css'}));
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url()),method=route.request().method();
    if(url.pathname.endsWith('/capabilities/'))return route.fulfill({json:{enabled,ready,message:ready?'Managed certificate signing is ready.':'An administrator must configure trusted certificates.',provider:'pkcs12',identity:'organization',instructions:'Review carefully.',can_request:permitted,can_sign:permitted,can_manage:permitted,signers:[{id:42,name:'Authorized signer'}]}});
    if(url.pathname.endsWith('/settings/')){
      if(method==='PUT'){const data=route.request().postDataJSON();assert.deepEqual(Object.keys(data).sort(),['enabled','instructions','profile_key','provider']);enabled=data.enabled;saves++;}
      return route.fulfill({json:{enabled,provider:'pkcs12',profile_key:'',instructions:'',ready,message:'An administrator must configure trusted certificates.',profiles:[]}});
    }
    if(url.pathname.endsWith('/requests/')){
      if(method==='POST'){const body=route.request().postData();assert.ok(body.includes('Reason for signature'));assert.ok(body.includes('signer'));creates++;return route.fulfill({status:201,json:{id:request.id}});}
      return route.fulfill({json:{count:1,results:[request]}});
    }
    if(url.pathname.endsWith(`/requests/${request.id}/`)){
      if(method==='POST'){const body=route.request().postData();assert.ok(body.includes('confirmed'));assert.ok(body.includes('true'));signs++;Object.assign(request,{status:'signed',can_sign:false,signed_at:'2026-12-05T10:20:00Z',signed_record_version:2,verification:{certificate_subject:'CN=Synthetic signing authority',identity:'organization',signature:'verified'}});}
      return route.fulfill({json:request});
    }
    return route.fulfill({json:{}});
  });
  for(const width of [1440,390]){
    await page.setViewportSize({width,height:1000});await page.goto(`${base}/.signature-review.html?signing-settings=1`);
    await expect(page.getByRole('heading',{name:'Digital signatures',exact:true})).toBeVisible();
    await expect(page.getByText('Setup required',{exact:true})).toBeVisible();
    await expect(page.locator('input[type=password]')).toHaveCount(0);await expect(page.locator('input[type=file]')).toHaveCount(0);
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth);assert.equal(overflow,false);
    await page.screenshot({path:`${dir}/signing-settings-${width}.png`});
  }
  await page.getByRole('switch',{name:'Enable digital signatures'}).click();await page.getByRole('button',{name:'Save settings',exact:true}).click();await expect(page.getByText('Signing settings saved.',{exact:true})).toBeVisible();assert.equal(saves,1);
  await page.goto(`${base}/.signature-review.html?signatures=1`);await page.getByRole('button',{name:'Request signature',exact:true}).click();
  await expect(page.getByText('An administrator must configure trusted certificates.',{exact:true}).last()).toBeVisible();
  await expect(page.getByRole('link',{name:'Configure digital signatures',exact:true})).toBeVisible();
  ready=true;await page.goto(`${base}/.signature-review.html?signatures=1`);await page.getByRole('button',{name:'Request signature',exact:true}).click();
  await page.getByLabel('Document title',{exact:true}).fill('A shared PDF');
  await page.getByLabel('Original PDF',{exact:true}).setInputFiles({name:'original.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF synthetic browser fixture')});
  await page.getByRole('combobox',{name:'Assigned signer',exact:true}).click();await page.getByRole('option',{name:'Authorized signer',exact:true}).click();
  await page.getByLabel('Reason for signing',{exact:true}).fill('Reason for signature');
  await page.getByRole('button',{name:'Request signature',exact:true}).last().click();await expect(page.getByRole('link',{name:'View signature request',exact:true})).toBeVisible();assert.equal(creates,1);
  await page.goto(`${base}/.signature-review.html?signatures=1&request=${request.id}`);
  await expect(page.getByRole('button',{name:'Sign PDF',exact:true})).toBeDisabled();
  await expect(page.getByText(/You will authorize use of the organization/)).toBeVisible();
  await page.getByRole('checkbox',{name:'I reviewed this PDF and authorize this digital signature.'}).check();await page.getByRole('button',{name:'Sign PDF',exact:true}).click();
  await expect(page.getByRole('button',{name:'Download signed PDF',exact:true})).toBeVisible();await expect(page.getByText('CN=Synthetic signing authority',{exact:true})).toBeVisible();assert.equal(signs,1);
  await page.screenshot({path:`${dir}/signature-request-390.png`});
  permitted=false;await page.goto(`${base}/.signature-review.html?signatures=1&signature-viewer=1`);
  await expect(page.getByRole('button',{name:'Request signature',exact:true})).toHaveCount(0);await expect(page.getByText('Your selected role cannot access signature requests.',{exact:true})).toBeVisible();
  assert.deepEqual(errors,[]);console.log('PASS shared signature configuration, setup-required state, request assignment, explicit signing consent, completion, role restrictions and mobile layout (synthetic API).');
}catch(e){if(page)await page.screenshot({path:`${dir}/signing-failure.png`}).catch(()=>{});throw e;}finally{await browser.close();}
