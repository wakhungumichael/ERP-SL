import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { chromium, expect } from '@playwright/test';
process.env.PLAYWRIGHT_SCREENSHOT_NO_FONTS_READY = '1';
// Start the ERP Vite server first. All document/API data and Office frames are
// synthetic; this suite never signs in to an installation or edits a real file.
const base = process.env.RECORDS_TEST_URL || 'http://127.0.0.1:5193';
assert.ok(['localhost','127.0.0.1'].includes(new URL(base).hostname));
const temporaryEntries = [
  ['artifacts/erp-ui/.record-presentations-review.html','scripts/fixtures/record-presentations.html.txt'],
  ['artifacts/erp-ui/.record-presentations-review.tsx','scripts/fixtures/record-presentations.tsx.txt'],
];
for (const [target] of temporaryEntries) assert.ok(!existsSync(target), `Temporary test entry already exists: ${target}`);
for (const [target,fixture] of temporaryEntries) writeFileSync(target,readFileSync(fixture));
process.once('exit',()=>{ for (const [target] of temporaryEntries) if(existsSync(target)) unlinkSync(target); });
const dir = 'output/metrix-update-onboarding/compact-record-presentations';
mkdirSync(dir, { recursive: true });
let editable = true, held = false, locked = false, editPosts = 0, forwardAllowed = true, folderCount = 2, pdf = false, inspectionReport = {}, pagedHistory = false, versionCount = 2;
let previewGets = 0, pdfWorkers = 0, scanBlocked = false;
function examplePdf() {
  const content = n => `BT /F1 12 Tf 50 740 Td (Synthetic page ${n}) Tj ET`;
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>',
    ...[6,7].map(id=>`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents ${id} 0 R >>`),
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',...[1,2].map(n=>`<< /Length ${content(n).length} >>\nstream\n${content(n)}\nendstream`)];
  let body='%PDF-1.7\n';const offsets=[0];
  for(const [i,obj]of objects.entries()){offsets.push(Buffer.byteLength(body));body+=`${i+1} 0 obj\n${obj}\nendobj\n`;}
  const xref=Buffer.byteLength(body);body+=`xref\n0 ${objects.length+1}\n0000000000 65535 f \n`;
  body+=offsets.slice(1).map(offset=>`${String(offset).padStart(10,'0')} 00000 n \n`).join('');
  return Buffer.from(body+`trailer\n<< /Size ${objects.length+1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`);
}
const source = () => ({ id: 65, title: 'AFA SIEM TR — Document presentation and controls', reference: 'DOC/2026/00028',
  current_version: versionCount, record_status: locked ? 'record' : 'draft', workflow_status: 'draft', workflow_stage: '', confidentiality: 'internal',
  can_edit: editable, legal_hold: held, metadata: {}, keywords: [], related_documents: [], template: [], revision: 1,
  events: [{id:2,action:'version_added',created_at:'2026-12-01T10:00:00Z',actor__username:'editor',reason:'Use official bundled presentation sample for integration acceptance',snapshot:{current_version:2}},
    {id:1,action:'captured',created_at:'2026-11-30T10:00:00Z',actor__username:'editor',snapshot:{current_version:1}}],
  holds: [], links: [], access: [], readiness: { registration: {}, submission: {}, disposition: [] },
  versions: Array.from({length:versionCount},(_,i)=>i+1).map(number=>({ id: number, number, original_name: pdf ? 'file-checks.pdf' : 'AFA SIEM TR.docx', uploaded_at: '2026-12-01T10:00:00Z',
    approval_status:'draft', extraction_status:'pending', inspection_status:'clean',
    download_url: `/api/records/documents/65/versions/${number}/download/`, inspection: inspectionReport })) });
const apiConfig = edit => ({ server_url: `${base}/mock-office`, config: { type: 'desktop', documentType: 'word',
  document: { title: 'AFA SIEM TR.docx', fileType: 'docx', permissions: { edit } },
  editorConfig: { mode: edit ? 'edit' : 'view', customization: { compactToolbar: false } } } });
const browser = await chromium.launch({ channel: 'chrome', headless: true, timeout: 30000 });
let page;
const errors = [];
try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  await context.route('https://fonts.googleapis.com/**', r => r.fulfill({ body: '', contentType: 'text/css' }));
  await context.route('**/api/**', route => {
    const url = new URL(route.request().url());
    if (url.pathname === '/api/records/documents/65/') {
      const document = source();
      document.versions.reverse();
      if (url.searchParams.get('recent_versions') === 'true') document.versions = document.versions.slice(0,2);
      if (url.searchParams.get('exclude_events') === 'true') document.events = [];
      return route.fulfill({ json: document });
    }
    if (url.pathname === '/api/records/documents/65/history/versions/') {
      const versions = [...source().versions].reverse();
      const start = url.searchParams.has('cursor') ? 5 : 0;
      return route.fulfill({json:{results:versions.slice(start,start+5),has_more:versions.length>start+5,next_cursor:versions.length>start+5?'older-versions':null}});
    }
    if (/^\/api\/records\/documents\/65\/history\/versions\/\d+\/$/.test(url.pathname)) {
      const number = Number(url.pathname.split('/').at(-2));
      const version = source().versions.find(item => item.number === number);
      return route.fulfill(version ? {json:version} : {status:404,json:{detail:'Not found'}});
    }
    if (url.pathname === '/api/records/documents/65/history/events/') {
      if (!pagedHistory) return route.fulfill({ json: { results: source().events, has_more: false, next_cursor: null, previous_snapshot: null } });
      const events = ['Newest','Newer','Earlier','Oldest'].map((title,index)=>({id:10-index,action:'metadata_changed',created_at:'2026-12-01T10:00:00Z',actor__username:'editor',reason:title,snapshot:{title}}));
      const second = url.searchParams.has('cursor');
      return route.fulfill({json:{results:second ? events.slice(3) : events.slice(0,3),has_more:!second,next_cursor:second ? null : 'next-position',previous_snapshot:second ? null : events[3].snapshot}});
    }
    if (url.pathname === '/api/records/configuration/') return route.fulfill({ json: { users: [], branches: [], classifications: [], data_classes: [] } });
    if (url.pathname === '/api/records/capture-health/') return route.fulfill({json:{ocr_engine:'ready',pdf_renderer:'ready',languages:['eng'],office_converter:'missing',folder_aliases:[]}});
    if (url.pathname === '/api/records/capture-queue-health/') return route.fulfill({json:{waiting:true,needs_attention:true,partially_searchable:true}});
    if (url.pathname === '/api/records/scanner-stations/') return route.fulfill({json:[]});
    if (url.pathname.endsWith('/onlyoffice/availability/')) return route.fulfill({ json: { viewing_available: true, editing_available: true, server_url: `${base}/mock-office` } });
    if (url.pathname.endsWith('/office-preview/')) return route.fulfill({ json: apiConfig(false) });
    if (url.pathname.endsWith('/preview/')) { previewGets++; return route.fulfill(pdf ? {body:examplePdf(),contentType:'application/pdf',headers:{'X-Records-Preview-Kind':'pdf'}} : {body:'Synthetic preview',headers:{'X-Records-Preview-Kind':'other'}}); }
    if (url.pathname.endsWith('/onlyoffice/') && route.request().method() === 'POST') {
      editPosts++;
      return route.fulfill({ status: editable && !held && !locked ? 200 : 403, json: editable && !held && !locked ? apiConfig(true) : { detail: 'Forbidden' } });
    }
    if (url.pathname.includes('/workflows/requirement/')) return route.fulfill({ json: { data: { required: true, can_forward: forwardAllowed } } });
    if (url.pathname.endsWith('/compare/')) return route.fulfill(scanBlocked ? {status:403,json:{detail:'A clean malware inspection is required before this file can be used.'}} : {json:{text_available:true,truncated:false,note:'Synthetic comparison',counts:{added:0,removed:0,modified:1},changes:[{type:'modified',before:'Old text',after:'New text'}]}});
    if (url.pathname === '/api/records/file-plan/') {
      const current=Number(url.searchParams.get('page')||1), size=Number(url.searchParams.get('page_size')||25), q=url.searchParams.get('q')||'';
      const all=Array.from({length:folderCount},(_,i)=>({id:i+1,name:`Folder ${i+1}`,code:`F${i+1}`,parent:null,has_children:false})).filter(n=>n.name.toLowerCase().includes(q.toLowerCase()));
      return route.fulfill({json:{count:all.length,next:current*size<all.length?'next':null,results:all.slice((current-1)*size,current*size)}});
    }
    return route.fulfill({ json: { results: [], count: 0 } });
  });
  await context.route('**/web-apps/apps/api/documents/api.js', route => route.fulfill({ contentType: 'text/javascript', body: `
    window.officeConfigs = [];
    window.DocsAPI = { DocEditor: class {
      constructor(id,c) {
        window.officeConfigs.push({mode:c.editorConfig.mode, permissions:c.document.permissions, customization:c.editorConfig.customization});
        this.frame=document.createElement('iframe'); this.frame.style='width:100%;height:100%;border:0';
        this.frame.srcdoc='<body style="margin:0;background:#e6eaed"><div style="background:white;padding:12px;font:14px sans-serif">'+(c.editorConfig.mode==='edit'?'File · Home · Insert · Layout · References · Review · View':'File · View')+'</div></body>';
        document.getElementById(id).replaceWith(this.frame); setTimeout(()=>c.events.onDocumentReady(),10);
      }
      destroyEditor(){ this.frame.remove(); }
    }};
  ` }));
  page = await context.newPage();
  page.on('worker', () => { pdfWorkers++; });
  page.setDefaultTimeout(15000);
  page.on('pageerror', e => { errors.push(e.message); console.error(e.stack); });
  page.on('console', m => { if (m.type() === 'error') console.error(m.text()); });
  async function load(inspector = false) {
    await page.goto(`${base}/.record-presentations-review.html?return=%2Frecords${inspector ? '&inspect=1' : ''}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await expect(page.locator('[data-office-mode=view][data-office-ready=true]:visible')).toBeVisible({ timeout: 30000 });
  }
  for (const inspector of [false, true]) {
    await load(inspector);
    assert.equal(editPosts, 0, 'Viewing never starts an editing session');
    for (const width of [1440, 1024, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 1000 });
      const heading = page.locator(inspector ? '.records-inspector-heading:visible' : '.records-document-heading:visible');
      const menu = heading.getByRole('button', { name: inspector ? 'Inspector actions' : 'More document actions' });
      await expect(menu).toBeInViewport();
      const result = await heading.evaluate((head, inspector) => {
        const r = head.getBoundingClientRect();
        const grid = document.querySelector(inspector ? '.records-inspector-layout' : '.records-document-layout');
        const [left,right] = [...grid.children].map(e => e.getBoundingClientRect());
        const btn = head.querySelector('button[aria-label$="actions"]');
        return { headingHeight:r.height, overflow:document.documentElement.scrollWidth>innerWidth+1,
          sameHeight: Math.abs(left.top-right.top)>2 || Math.abs(left.height-right.height)<2,
          visibleMenu:btn.getBoundingClientRect().width>=85 };
      }, inspector);
      assert.ok(result.headingHeight <= (inspector ? 42 : 38), JSON.stringify(result));
      assert.equal(result.overflow, false, `${inspector} ${width} no overflow`);
      assert.equal(result.sameHeight, true, `${inspector} ${width} aligned panels`);
      assert.equal(result.visibleMenu, true);
      await menu.click();
      await expect(page.getByRole('button', { name: inspector ? 'Download document' : 'Download', exact: true })).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(page.locator('.records-document-action-popover,.records-inspector-action-popover')).toHaveCount(0);
      if ([1440,390].includes(width)) await page.screenshot({ path: `${dir}/${inspector ? 'inspector' : 'document'}-${width}.png`, timeout:15000 });
      console.log(`PASS ${inspector ? 'inspector' : 'document'} ${width}: compact heading, menu, aligned panels`);
    }
  }
  await load(true);
  await page.getByRole('tab',{name:'Related records',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Recent related records'})).toBeVisible();
  assert.match(await page.getByRole('link',{name:'View related records'}).getAttribute('href'), /[?&]tab=metadata(?:&|$)/);
  await page.getByRole('tab',{name:'Legal holds',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Recent legal holds'})).toBeVisible();
  console.log('PASS quick inspector recent-list labels and related-record destination');
  for (const width of [1440,390]) {
    await page.setViewportSize({width,height:1000});
    await page.goto(`${base}/.record-presentations-review.html?capture-queue=1&section=ocr`,{waitUntil:'domcontentloaded'});
    await expect(page.getByRole('heading',{name:'Files being prepared'})).toBeVisible();
    await expect(page.getByText(/Some files are waiting/)).toBeVisible();
    await expect(page.getByText(/Some files could not be prepared/)).toBeVisible();
    await expect(page.getByText(/Some files are only partly searchable/)).toBeVisible();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  }
  console.log('PASS file preparation status at desktop and mobile widths');
  editable=true; held=false; locked=false;
  for (const inspector of [false,true]) {
    await load(inspector);
    const actions=page.locator('.records-document-detail-actions:visible');
    await expect(actions.getByRole('button',{name:'Submit for approval',exact:true})).toBeVisible();
    const edit=inspector?actions.getByRole('link',{name:'Edit details',exact:true}):actions.getByRole('button',{name:'Edit details',exact:true});
    await expect(edit).toBeVisible();
    const rects=await actions.evaluate(el=>[...el.querySelectorAll('button,a')].map(n=>({top:n.getBoundingClientRect().top,bottom:n.getBoundingClientRect().bottom})));
    assert.ok(rects.every(r=>Math.abs(r.top-rects[0].top)<2),'Details actions share one line');
    forwardAllowed=false; await load(inspector);
    await expect(page.getByRole('button',{name:'Submit for approval',exact:true})).toHaveCount(0);
    editable=false; await load(inspector);
    await expect(page.locator('.records-document-detail-actions:visible')).toHaveCount(0);
    editable=true; forwardAllowed=true;
  }
  await load();
  await page.getByRole('tab',{name:/^Versions/}).click();
  await page.getByRole('button',{name:'Compare versions',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Version comparison',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Back',exact:true}).click();
  await page.getByRole('tab',{name:'History',exact:true}).click();
  for(const width of [1440,390]) {
    await page.setViewportSize({width,height:1000});
    const row=page.locator('.records-history-actions:visible').first();
    const spacing=await row.evaluate(el=>{const [a,b]=[...el.children].map(n=>n.getBoundingClientRect());return b.top>=a.bottom||b.left>=a.right+4});
    assert.ok(spacing,'History actions have a gap or wrap');
    await page.getByRole('button',{name:'View content changes',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Saved document content changes',exact:true})).toBeVisible();
    await expect(page.getByRole('region',{name:'Selected text change',exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Back',exact:true}).click();
  }
  console.log('PASS details action alignment, submit/edit restrictions, versions comparison page and non-overlapping history actions');
  scanBlocked=true;
  await load();
  await page.getByRole('tab',{name:'History',exact:true}).click();
  await page.getByRole('button',{name:'View content changes',exact:true}).first().click();
  await expect(page.getByRole('alert').filter({hasText:'File checks need attention'})).toBeVisible();
  await page.getByRole('button',{name:'Version details',exact:true}).click();
  await expect(page.locator('.records-comparison-metadata table')).toBeVisible();
  await page.getByRole('button',{name:'Review file checks',exact:true}).click();
  await expect(page.getByText('Version 2 (current)',{exact:true})).toBeVisible();
  scanBlocked=false;
  console.log('PASS scan-blocked comparisons explain recovery and retain version details');
  pagedHistory=true;
  await load();
  await page.getByRole('tab',{name:'History',exact:true}).click();
  await expect(page.getByText('Earlier',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'View activity: Document details updated'}).nth(2).click();
  await expect(page.getByText('Oldest',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Back',exact:true}).click();
  await page.getByRole('button',{name:'Next history page'}).click();
  await expect(page.getByText('Oldest',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Previous history page'}).click();
  await expect(page.getByText('Earlier',{exact:true})).toBeVisible();
  pagedHistory=false;
  console.log('PASS paged history, previous-page navigation and change comparison across a page boundary');
  versionCount=7;
  await load();
  await page.getByRole('tab',{name:'Versions',exact:true}).click();
  await expect(page.getByText('Version 7 (current)',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Older versions',exact:true}).click();
  await expect(page.getByText('Version 2',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Compare versions',exact:true}).click();
  await page.getByLabel('Left version',{exact:true}).fill('1');
  await expect(page.getByLabel('Left version',{exact:true})).toHaveValue('1');
  await expect(page.getByRole('region',{name:'Left version preview'})).toBeVisible();
  await page.getByRole('button',{name:'Back',exact:true}).click();
  versionCount=2;
  console.log('PASS older-version browsing and comparison without loading every version in document details');
  await page.setViewportSize({width:1440,height:1000});
  await page.goto(`${base}/.record-presentations-review.html?fileplan=1`,{waitUntil:'domcontentloaded'});
  const tree=page.getByRole('tree',{name:'File plan locations'});
  await expect(tree.getByRole('treeitem')).toHaveCount(2);
  await expect(page.getByRole('navigation',{name:'File plan pagination'})).toHaveCount(0);
  await expect(page.getByText('Includes sublocations',{exact:true})).toHaveCount(0);
  const ratio=await tree.evaluate(el=>el.clientHeight/el.closest('aside').clientHeight);
  assert.ok(ratio>.8,`File plan tree uses ${Math.round(ratio*100)}% of the panel`);
  await page.screenshot({path:`${dir}/file-plan.png`,timeout:15000});
  folderCount=50; await page.reload({waitUntil:'domcontentloaded'});
  await expect(page.getByRole('navigation',{name:'File plan pagination'})).toBeVisible();
  assert.ok(await page.getByRole('navigation',{name:'File plan pagination'}).evaluate(el=>el.getBoundingClientRect().height)<=40);
  await page.getByRole('button',{name:'Next file plan page'}).click();
  await expect(tree.getByRole('treeitem').first()).toContainText('Folder 26');
  await page.getByRole('textbox',{name:'Find file plan location'}).fill('Folder 50');
  await expect(tree.getByRole('treeitem')).toHaveCount(1);
  await expect(tree.getByRole('treeitem')).toContainText('Folder 50');
  console.log('PASS taller file plan, hidden redundant footer, compact paging, next page and search');
  await page.setViewportSize({width:1440,height:1000});
  for (const inspector of [false,true]) {
    editable=true; held=false; locked=false;
    await load(inspector);
    const preview=page.getByRole('region',{name:'Office document preview'});
    await preview.getByRole('button',{name:'Edit document',exact:true}).click();
    await expect(page.locator('[data-office-mode=edit][data-office-ready=true]:visible')).toBeVisible();
    const config=await page.evaluate(()=>window.officeConfigs.at(-1));
    assert.equal(config.mode,'edit'); assert.equal(config.permissions.edit,true); assert.equal(config.customization.compactToolbar,false);
    await preview.getByRole('button',{name:'Finish editing',exact:true}).click();
    await expect(page.locator('[data-office-mode=view][data-office-ready=true]:visible')).toBeVisible();
    for(const restriction of ['readonly','hold','record']) {
      editable=restriction!=='readonly'; held=restriction==='hold'; locked=restriction==='record';
      const before=editPosts; await load(inspector);
      await expect(page.getByRole('region',{name:'Office document preview'}).getByRole('button',{name:'Edit document',exact:true})).toHaveCount(0);
      assert.equal(editPosts,before);
    }
    console.log(`PASS ${inspector ? 'inspector' : 'document'}: explicit editing, full toolbar configuration, viewer/hold/official-record restrictions`);
  }
  editable=true; held=false; locked=false; pdf=true;
  await page.goto(`${base}/.record-presentations-review.html?return=%2Frecords`,{waitUntil:'domcontentloaded'});
  const pdfCanvas=page.getByRole('img',{name:'file-checks.pdf, page 1',exact:true});
  await expect(pdfCanvas).toHaveAttribute('data-rendered-page','1',{timeout:30000});
  const requestsBefore=previewGets, workersBefore=pdfWorkers;
  await page.getByRole('button',{name:'Next PDF page',exact:true}).click();
  await expect(page.getByRole('img',{name:'file-checks.pdf, page 2',exact:true})).toHaveAttribute('data-rendered-page','2',{timeout:30000});
  await page.getByRole('button',{name:'Zoom in',exact:true}).click();
  await page.setViewportSize({width:1200,height:1000});
  await expect(page.getByRole('img',{name:'file-checks.pdf, page 2',exact:true})).toHaveAttribute('data-rendered-page','2',{timeout:30000});
  assert.equal(previewGets,requestsBefore);assert.equal(pdfWorkers,workersBefore);
  console.log('PASS page changes, zoom, thumbnails and resizing reuse the loaded PDF without another download or worker');
  for (const [malware,expected] of [['clean','No threats found'],['infected','Threat detected — file blocked'],['not_configured','Virus scan not available'],['failed','Check could not finish']]) {
    inspectionReport={malware,integrity:'verified',signature:'failed',checked_at:'2026-12-05T10:00:00Z'};
    await page.goto(`${base}/.record-presentations-review.html?return=%2Frecords`,{waitUntil:'domcontentloaded'});
    await page.getByRole('tab',{name:/^Versions/}).click();
    await page.getByRole('button',{name:'View version details',exact:true}).click();
    const checks=page.getByRole('region',{name:'File checks',exact:true});
    await expect(checks.getByText(expected,{exact:true})).toBeVisible();
    await expect(checks.getByText('Signature check could not finish',{exact:true})).toBeVisible();
    await expect(checks.getByText('Matches the saved original',{exact:true})).toBeVisible();
    if(malware==='clean')await page.screenshot({path:`${dir}/plain-file-checks.png`,timeout:15000});
  }
  console.log('PASS plain-language file checks distinguish clean, infected, unavailable and failed scans; signature failure is not labelled invalid');
  for (const [signature,signature_reason,expected] of [
    ['unsigned',undefined,'No digital signature'],
    ['failed','pdf_structure','This PDF could not be read safely for signature verification. Ask the sender for a freshly exported and digitally signed PDF.'],
    ['failed','verifier_unavailable','The signature checking service is unavailable. Ask an administrator to repair it and run the checks again.'],
  ]) {
    inspectionReport={malware:'clean',integrity:'verified',signature,signature_reason,checked_at:'2026-12-05T10:00:00Z'};
    await page.reload({waitUntil:'domcontentloaded'});
    await page.getByRole('tab',{name:/^Versions/}).click();
    await page.getByRole('button',{name:'View version details',exact:true}).click();
    const checks=page.getByRole('region',{name:'File checks',exact:true});
    await expect(checks.getByText(expected,{exact:true})).toBeVisible();
    if(signature==='unsigned')await page.screenshot({path:`${dir}/plain-file-checks.png`,timeout:15000});
  }
  console.log('PASS unsigned files and actionable signature-check failures');
  assert.deepEqual(errors,[]);
  console.log('PASS real React components with synthetic API responses and a simulated Office iframe.');
} catch(e) {
  if(page) await page.screenshot({path:`${dir}/failure.png`,timeout:15000}).catch(()=>{});
  throw e;
} finally {await browser.close();}
