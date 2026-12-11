import assert from 'node:assert/strict';
import {existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync} from 'node:fs';
import {chromium, expect} from '@playwright/test';

const base = process.env.SIGNING_TEST_URL || 'http://127.0.0.1:5194';
assert.ok(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const targets = [['artifacts/erp-ui/.signing-product-review.html', 'scripts/fixtures/signing-product.html.txt'], ['artifacts/erp-ui/.signing-product-review.tsx', 'scripts/fixtures/signing-product.tsx.txt']];
for (const [file] of targets) assert.ok(!existsSync(file), `Review fixture already exists: ${file}`);
for (const [file, fixture] of targets) writeFileSync(file, readFileSync(fixture));
const output = 'output/digital-signature-engine'; mkdirSync(output, {recursive:true});
const pdf = readFileSync(`${output}/review.pdf`);
let channelSaves = 0, signatures = 0, creates = 0;
let policy = {enabled:true,allow_external:true,require_otp:false,allow_delegation:false,reminder_days:3,permitted_methods:['click_to_sign','drawn_signature','uploaded_signature','otp_verification','certificate_based'],default_expiry_days:14,retention_days:2555,max_document_bytes:20971520,approved_providers:[]};
let channels = {email_enabled:true,sms_enabled:false,invite_by_email:true,invite_by_sms:false,otp_channel:'email',sms_configuration:'sms-config'};
const record = {id:'11111111-1111-4111-8111-111111111111',title:'Supplier agreement',status:'pending_signature',method:'click_to_sign',assurance:'electronic_acceptance',mode:'sequential',requested_by:1,expires_at:'2027-01-05T12:00:00Z',reason:'Contract execution',requires_otp:false,allow_delegation:false,
  signatories:[{id:'22222222-2222-4222-8222-222222222222',name:'Review signer',email:'review@example.com',user_id:42,kind:'signer',order:1,status:'pending',eligible:true}],fields:[],verifications:[]};
const overview = {counts:{pending_signature:1,completed:2,partially_signed:1},awaiting_me:1,enabled:true,methods:policy.permitted_methods,allow_external:true,user_id:42,permissions:['view','create','submit','sign','approve','cancel','verify','download','view_audit','manage_settings','manage_providers','manage_workflows','manage_subscriptions'],platform_admin:true};
const browser = await chromium.launch({channel:'chrome',headless:true});
try {
  const page = await browser.newPage({viewport:{width:1440,height:1100}});
  const errors = []; page.on('pageerror', error => errors.push(error.message));
  await page.route('https://fonts.googleapis.com/**', route => route.fulfill({body:'',contentType:'text/css'}));
  await page.route('**/api/signing/v1/**', async route => {
    const path = new URL(route.request().url()).pathname.replace('/api/signing/v1/','');
    const method = route.request().method();
    const body = method === 'POST' || method === 'PUT' ? route.request().postData() : null;
    const data = body && route.request().headers()['content-type']?.includes('application/json') ? JSON.parse(body) : null;
    if (path === 'overview/') return route.fulfill({json:overview});
    if (path === 'participants/') return route.fulfill({json:[{id:42,name:'Review signer',email:'review@example.com'}]});
    if (path === 'profiles/' || path === 'workflows/') return route.fulfill({json:[]});
    if (path === 'providers/') return route.fulfill({json:[{code:'sms-demo',name:'Configured SMS gateway',category:'identity',accreditation:'unverified',accreditation_reference:'',verification_source:'',verified_on:null,active:true}]});
    if (path === 'provider-configurations/') return route.fulfill({json:[{id:'sms-config',provider:'sms-demo',adapter:'generic_http_sms',environment:'sandbox',active:true,profile_key:'',priority:100}]});
    if (path === 'messages/') return route.fulfill({json:[]});
    if (path === 'notification-settings/') {
      if (method === 'PUT') {channels=data; channelSaves++;}
      return route.fulfill({json:channels});
    }
    if (path === 'policy/') {if (method === 'PUT') policy=data; return route.fulfill({json:policy});}
    if (path === 'documents/' && method === 'POST') {assert.ok(body.includes('contract.pdf')); return route.fulfill({status:201,json:{id:'33333333-3333-4333-8333-333333333333',page_count:2}});}
    if (path === 'signing-requests/') {
      if (method === 'POST') {assert.equal(data.signatories.length,1); assert.equal(data.fields.length,1); assert.equal(data.fields[0].page,2); creates++; return route.fulfill({status:201,json:record});}
      return route.fulfill({json:{count:1,results:[record]}});
    }
    if (path.endsWith('/files/original/')) return route.fulfill({body:pdf,contentType:'application/pdf'});
    if (path === `signing-requests/${record.id}/`) {
      if (method === 'POST' && data.action === 'sign') {assert.equal(data.consent,true); signatures++; record.status='completed'; record.signatories[0].status='signed';}
      return route.fulfill({json:record});
    }
    if (path === 'public/invitation/') {
      if (data.action === 'file') return route.fulfill({body:pdf,contentType:'application/pdf'});
      return route.fulfill({json:{title:'External agreement',name:'External signer',kind:'signer',method:'otp_verification',requires_otp:true,expires_at:record.expires_at,eligible:true,fields:[]}});
    }
    if (path === 'public/challenge/') return route.fulfill({json:data.action === 'verify' ? {proof:'synthetic-proof'} : {message:'Verification code queued through SMS.'}});
    if (path === 'public/action/') {assert.equal(data.proof,'synthetic-proof'); assert.equal(data.consent,true); return route.fulfill({json:{status:'completed',message:'Your action has been recorded.'}});}
    return route.fulfill({json:{}});
  });
  await page.goto(`${base}/.signing-product-review.html`);
  await expect(page.getByRole('heading',{name:'Document signing',exact:true})).toBeVisible();
  await page.screenshot({path:`${output}/workspace-desktop.png`,fullPage:true});
  await page.getByRole('button',{name:'Open',exact:true}).click();
  await expect(page.getByRole('button',{name:'Sign document',exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Review original PDF'}).click();
  await expect(page.getByText('Page 1 of 2',{exact:true})).toBeVisible({timeout:20000});
  await page.getByRole('checkbox',{name:/I reviewed this PDF/}).check();
  await page.getByRole('button',{name:'Sign document',exact:true}).click();
  await expect(page.getByRole('button',{name:'Download signed PDF'})).toBeVisible(); assert.equal(signatures,1);
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'New signing request'}).click();
  await page.getByLabel('Document title',{exact:true}).fill('Contract review');
  await page.getByLabel('PDF or DOCX document').setInputFiles({name:'contract.pdf',mimeType:'application/pdf',buffer:pdf});
  await page.getByRole('combobox',{name:'Participant 1 directory'}).selectOption('42');
  await page.getByRole('button',{name:'Review and place fields'}).click();
  await expect(page.getByText('Page 1 of 2',{exact:true})).toBeVisible({timeout:20000});
  await page.getByRole('button',{name:'Next page',exact:true}).click();
  await page.getByRole('button',{name:'Add field',exact:true}).click();
  await expect(page.getByText('Field 1, page 2',{exact:true})).toBeVisible();
  await page.screenshot({path:`${output}/field-placement-desktop.png`,fullPage:true});
  await page.getByRole('button',{name:'Save draft',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Supplier agreement',exact:true})).toBeVisible(); assert.equal(creates,1);
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await page.getByRole('checkbox',{name:'Enable SMS',exact:true}).check();
  await page.getByRole('checkbox',{name:'Send invitations by SMS',exact:true}).check();
  await page.getByLabel('Verification code channel').selectOption('sms');
  await page.getByRole('button',{name:'Save delivery channels',exact:true}).click();
  await expect(page.getByText('Notification settings saved.',{exact:true})).toBeVisible(); assert.equal(channelSaves,1); assert.equal(channels.otp_channel,'sms');
  await page.setViewportSize({width:390,height:1000});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),false);
  await page.screenshot({path:`${output}/notification-settings-mobile.png`,fullPage:true});
  await page.getByRole('button',{name:'Providers',exact:true}).click();
  await expect(page.getByRole('heading',{name:'SMS gateway integration',exact:true})).toBeVisible();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth),false);
  await page.screenshot({path:`${output}/sms-provider-mobile.png`,fullPage:true});
  await page.goto(`${base}/.signing-product-review.html?invite#token=synthetic-invitation`);
  await expect(page.getByRole('heading',{name:'External agreement'})).toBeVisible();
  await page.getByRole('button',{name:'Review PDF',exact:true}).click();
  await page.getByRole('button',{name:'Send verification code'}).click();
  await expect(page.getByText('Verification code queued through SMS.')).toBeVisible();
  await page.getByLabel('Verification code',{exact:true}).fill('123456');
  await page.getByRole('button',{name:'Verify code',exact:true}).click();
  await page.getByRole('checkbox',{name:/I reviewed this PDF/}).check();
  await page.getByRole('button',{name:'Sign document',exact:true}).click();
  await expect(page.getByText('Your action has been recorded.')).toBeVisible();
  assert.deepEqual(errors,[]);
  console.log('Signing UI checks passed: dashboard, PDF placement, consent, SMS administration, mobile layout and external OTP signing.');
} finally {
  await browser.close();
  for (const [file] of targets) if (existsSync(file)) unlinkSync(file);
}
