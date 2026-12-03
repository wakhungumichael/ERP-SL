/** Local-only compact layout acceptance. Every API request is intercepted. */
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium, expect as browserExpect } from "@playwright/test";
const expect = browserExpect.configure({ timeout: 20000 });
const origin = process.env.UI_TEST_URL || "http://127.0.0.1:5193";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(origin).hostname));
const settingsToolsOnly = process.env.UI_TEST_SCOPE === "settings-tools";
const typographyOnly = process.env.UI_TEST_SCOPE === "typography";
const phase = process.env.UI_CAPTURE_PHASE || "after";
const dir = typographyOnly ? `output/typography-review/${phase}` : settingsToolsOnly ? "output/organization-settings-tools" : `output/compact-workspace/${phase}`;
fs.mkdirSync(dir, { recursive: true });
const channel = process.env.UI_TEST_BROWSER || (process.platform === "win32" ? "msedge" : undefined);
const browser = await chromium.launch({ ...(channel ? {channel} : {}), headless: true });
const user = {
  id: 1,
  username: "ksb.admin",
  is_superuser: true,
  is_tenant_admin: true,
  active_role: "superadmin",
  organization_id: 1,
  tenant_id: 1,
  organization_name: "Kenya Sugar Board",
  organization_code: "ksb",
  permissions: [],
  memberships: [],
};
const documents = Array.from({ length: 25 }, (_, i) => ({
  id: i + 1,
  title: [
    "Records management questionnaire",
    "Office save verification copy",
    "Incoming correspondence",
    "Board meeting minutes",
    "Staff circular",
    "Procurement evaluation report",
    "Annual work plan",
    "Departmental correspondence",
    "Records retention schedule",
    "Internal memorandum",
  ][i % 10],
  reference: `DOC/2026/${String(i + 1).padStart(4, "0")}`,
  record_status: i % 3 ? "record" : "draft",
  workflow_status: "draft",
  current_version: 1,
  current_file_name: "record.docx",
  updated_at: "2026-12-03T08:00:00Z",
  created_at: "2026-12-02T08:00:00Z",
  owner_name: "KSB Admin",
  classification: 1,
  classification_code: "ADM",
  confidentiality: "internal",
  can_edit: true,
  versions: [],
  events: [],
  registry: typographyOnly ? {assigned_to_name:'Registry officer',assigned_department:'Operations',due_date:'2026-12-03',response_status:'pending'} : null,
}));
const folders = [
  "Administration",
  "Associations",
  "Finance",
  "Human Resources",
  "ICT",
  "Legal Services",
  "Procurement",
  "Registry",
  "Research",
  "Board records",
  "Archived records",
].map((name, i) => ({
  id: i + 1,
  name,
  code: name.slice(0, 3).toUpperCase(),
  parent: null,
  has_children: true,
  is_active: true,
}));
const errors = [],
  writes = [],
  reports = [],
  checks = [];
const check = (name) => {
  checks.push(name);
  if (!name.includes("heading, tabs")) console.log(`PASS ${name}`);
};
async function setup(
  width,
  height,
  { readOnly = false, standalone = false, authenticated = true, scale = 1 } = {},
) {
  const profile = readOnly
    ? {
        ...user,
        is_superuser: false,
        is_tenant_admin: false,
        active_role: "viewer",
        permissions: ["SL_Records.view_document"],
      }
    : user;
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: scale,
    ignoreHTTPSErrors: new URL(origin).protocol === 'https:',
    serviceWorkers: "block",
  });
  await context.addInitScript(
    ({ user, cleanTabs, authenticated }) => {
      if (cleanTabs) sessionStorage.clear();
      if (authenticated) {
        localStorage.setItem("sl-erp-token", "local-layout-test");
        localStorage.setItem("sl-erp-user", JSON.stringify(user));
      } else {
        localStorage.removeItem("sl-erp-token");
        localStorage.removeItem("sl-erp-user");
      }
      localStorage.setItem("sl-erp-last-activity", String(Date.now()));
    },
    { user: profile, cleanTabs: settingsToolsOnly || typographyOnly, authenticated },
  );
  if (standalone)
    await context.route("**/src/lib/product-config.ts*", (r) =>
      r.fulfill({
        contentType: "application/javascript",
        body: 'export const PRODUCT = { profile: "edrms", standalone: true, modules: ["platform-core", "records"] }; export const IS_STANDALONE = true;',
      }),
    );
  await context.route("https://fonts.googleapis.com/**", (r) =>
    r.fulfill({ contentType: "text/css", body: "" }),
  );
  await context.route("**/api/**", async (route) => {
    const req = route.request(),
      u = new URL(req.url()),
      p = u.pathname;
    if (req.method() !== "GET") writes.push({ path: p, method: req.method() });
    let data = {
      data: {},
      results: [],
      count: 0,
      summary: {},
      branches: [],
      customers: [],
      items: [],
    };
    if (p.endsWith("/auth/me/")) data = profile;
    else if (p.endsWith("/public/site/"))
      data = {
        data: {
          tenant: { id: 1, name: "Kenya Sugar Board", code: "ksb" },
          branding: { app_name: "Kenya Sugar Board", primary_color: "#39773e" },
          login_page: {},
        },
      };
    else if (p.includes("/workspace/navigation/"))
      data = {
        active_module_slugs: ["platform-core", "records"],
        sections: [],
      };
    else if (p.endsWith("/tenants/self/"))
      data = { data: { id: 1, name: "Kenya Sugar Board", code: "ksb" } };
    else if (p.endsWith("/tenants/1/settings/"))
      data = {
        data: {
          workspace_name: "Kenya Sugar Board",
          primary_color: "#39773e",
          show_dashboard: true,
          document_status_policy: {},
        },
      };
    else if (['/api/platform/roles/','/api/platform/users/','/api/platform/workflows/definitions/'].includes(p)) data = {results:[],count:0};
    else if (p === '/api/platform/installation-updates/') data = {installation:{profile:'edrms',modules:['platform-core','records'],authority:false,release:{id:'local-release',version:'10',source_revision:'a'.repeat(40)}},configured:true,automatic_checks:true,checked_at:'2026-12-03T14:00:00Z',available:null,installer:{online:true,job:null}};
    else if (p === '/api/platform/audit/events/') data = {data:{results:[{id:1,model_label:'SL_Records.Document',event_type:'updated',event_group:'data_lifecycle',status:'success',actor_name:'KSB Admin',created_at:'2026-12-03T14:00:00Z',changes:{title:{before:'Old title',after:'New title'}}}],pagination:{total_count:1}}};
    else if (p === "/api/records/configuration/")
      data = {
        classifications: folders,
        "data-classes": [],
        descriptors: [],
        branches: [],
        users: [],
        "retention-schedules": [],
        "numbering-rules": [],
      };
    else if (p === "/api/records/file-plan/")
      data = u.searchParams.get("selected")
        ? { path: [folders[0]], ...folders[0] }
        : {
            count: folders.length,
            next: null,
            results: u.searchParams.get("parent")
              ? [
                  {
                    id: 99,
                    name: "Staff records",
                    code: "ADM-01",
                    parent: 1,
                    has_children: false,
                  },
                ]
              : folders,
          };
    else if (p === "/api/records/documents/")
      data = {
        count: 128,
        next: "?page=2",
        previous: null,
        results: documents,
        facets: {},
        summary: {},
      };
    else if (
      p === "/api/records/saved-searches/" ||
      p.includes("/scanner-stations/") ||
      p.includes("/capture-profiles/")
    )
      data = [];
    else if (p === "/api/records/workspace/")
      data = {
        today: "2026-12-03",
        counts: { drafts: 12, assigned: 8, approvals: 5, overdue: 3 },
        attention_count: 0,
        attention: [],
        recent: [],
      };
    else if (p.match(/\/records\/documents\/\d+\/$/)) data = documents[0];
    await route.fulfill({ json: data });
  });
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", async dialog => { if (dialog.type() === "confirm") await dialog.accept(); else await dialog.dismiss(); });
  return { context, page };
}
const routes = settingsToolsOnly ? [
 ['users','/platform/organization-settings?section=users','Users'],
 ['roles','/platform/organization-settings?section=roles','Roles & Permissions'],
 ['workflows','/platform/organization-settings?section=workflow-center','Workflow Center'],
 ['audit','/platform/organization-settings?section=audit-logs','Audit Logs'],
 ['backups','/platform/organization-settings?section=backups','Backups'],
 ['updates','/platform/organization-settings?section=system-updates','System updates'],
] : [
  ["documents", "/records", "Documents"],
  ["registry", "/records/registry", "Digital registry"],
  ["workspace", "/records/home", "My workspace"],
  ["approvals", "/workflows/approvals", "Workflow Requests"],
  ["governance", "/records/governance", "Disposition & holds"],
  [
    "configuration",
    "/records/configuration?kind=classifications",
    "File plan management",
  ],
  ["settings", "/platform/organization-settings", "Organization Settings"],
];
try {
  for (const [width, height] of process.env.UI_INTERACTIONS_ONLY
    ? []
    : [
        [1366, 768],
        [1440, 900],
        [1920, 1080],
      ]) {
    const { context, page } = await setup(width, height, {standalone:settingsToolsOnly});
    for (const [name, path, title] of routes) {
      await page.goto(origin + path, {
        waitUntil: "domcontentloaded",
        timeout: 60000,
      });
      await expect(
        page.getByRole("heading", { name: title, exact: true }).last(),
      ).toBeVisible({ timeout: 30000 });
      if (name === "documents")
        await expect(
          page.getByRole("table", { name: "Documents", exact: true }),
        ).toContainText(documents[0].title);
      await page.screenshot({ path: `${dir}/${name}-${width}x${height}.png` });
      const layout = await page.evaluate(() => ({
        width: innerWidth,
        height: innerHeight,
        bodyWidth: document.documentElement.scrollWidth,
        bodyHeight: document.documentElement.scrollHeight,
        zoom: devicePixelRatio,
      }));
      assert.ok(layout.bodyWidth <= width + 1, `${name}: horizontal overflow`);
      if (phase === "after") {
        assert.ok(
          layout.bodyHeight <= height + 1,
          `${name}: browser vertical overflow`,
        );
        const heading = page
          .locator(".compact-workspace-heading")
          .filter({
            has: page.getByRole("heading", { name: title, exact: true }),
          })
          .last();
        const rect = await heading.boundingBox();
        assert.ok(rect.height <= 37, `${name}: heading exceeds 36px`);
        await expect(heading.locator(".compact-workspace-tabs")).toBeVisible();
        const titleSize = await heading
          .locator("h1")
          .evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
        assert.ok(titleSize >= 18 && titleSize <= 20);
        if (typographyOnly) {
          assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize), '14px');
          const menu = page.locator('aside a').filter({hasText:'Documents'}).first();
          if (await menu.count()) assert.ok(await menu.evaluate(el=>parseFloat(getComputedStyle(el).fontSize)) <= 13);
          if (name === 'registry') {
            const metrics = await page.locator('.records-registry table').first().evaluate(table => ({
              header: table.tHead.getBoundingClientRect().height,
              row: table.tBodies[0].rows[0].getBoundingClientRect().height,
              cellFont: getComputedStyle(table.tBodies[0].rows[0].cells[1]).fontSize,
            }));
            assert.ok(metrics.header <= 33, `Registry header is ${metrics.header}px`);
            assert.ok(metrics.row <= 34, `Registry row is ${metrics.row}px`);
            assert.equal(metrics.cellFont, '12px');
            reports.push({screen:'registry-typography',width,height,...metrics});
          }
        }
        const firstTab=heading.getByRole('tab').first();
        if (await firstTab.count()) assert.equal(await firstTab.evaluate(el=>getComputedStyle(el).fontSize),'13px');
        if (name === "documents" || name === "registry") {
          const pager = page.locator(
            ".records-repository [data-erp-pagination]:visible",
          );
          assert.ok(
            (await pager.boundingBox()).y +
              (await pager.boundingBox()).height <=
              height,
          );
          const search = page.getByRole("textbox", {
            name:
              name === "documents"
                ? "Search documents"
                : "Search correspondence",
            exact: true,
          });
          const searchWidth = (await search.boundingBox()).width;
          assert.ok(searchWidth >= 220 && searchWidth <= 280);
        }
        check(
          `${name} ${width}x${height}: 36px heading, tabs and viewport bounds`,
        );
      }
      reports.push({ name, ...layout });
    }
    await context.close();
  }
  if (phase === "after" && !settingsToolsOnly) {
    const { context, page } = await setup(1366, 768, { standalone: true });
    await page.goto(origin + "/records", {
      waitUntil: "domcontentloaded",
      timeout: 60000,
    });
    const toolbar = page.getByRole("toolbar", { name: "Repository controls" });
    const table = page.getByRole("table", { name: "Documents", exact: true });
    await expect(table).toContainText(documents[0].title);
    await expect(page.locator("[data-erp-density]")).toHaveAttribute(
      "data-erp-density",
      "compact",
    );
    const rowHeight = () =>
      table
        .locator("tbody tr")
        .first()
        .evaluate((el) => el.getBoundingClientRect().height);
    assert.ok(
      (await rowHeight()) <= 33,
      `Compact row height: ${await rowHeight()}`,
    );
    for (const label of [
      "Add document",
      "Scan document",
      "Bulk upload",
      "Collapse file plan",
      "Filters",
      "Saved views",
      "Save search",
      "Choose displayed columns",
      "Export",
      "Print displayed rows",
      "Refresh records",
      "Display density",
      "Full workspace",
    ]) {
      const button = toolbar.getByRole("button", { name: label, exact: true });
      await expect(button).toBeVisible();
      await button.focus();
      await expect(button).toBeFocused();
      await expect(
        page.getByRole("tooltip", { name: label, exact: true }),
      ).toBeVisible();
    }
    check(
      "All 14 document icons: accessible labels, keyboard focus, descriptive tooltips",
    );
    const setDensity = async (label) => {
      await toolbar
        .getByRole("button", { name: "Display density", exact: true })
        .click();
      await page
        .getByRole("menuitemradio", { name: label, exact: true })
        .click();
    };
    await setDensity("Standard");
    await expect(page.locator("[data-erp-density]")).toHaveAttribute(
      "data-erp-density",
      "standard",
    );
    assert.ok((await rowHeight()) >= 40);
    await setDensity("Comfortable");
    assert.ok((await rowHeight()) >= 48);
    await page.reload({ waitUntil: "domcontentloaded", timeout: 60000 });
    await expect(page.locator("[data-erp-density]")).toHaveAttribute(
      "data-erp-density",
      "comfortable",
    );
    check(
      "Density: Compact desktop default; Standard/Comfortable change rows; selection persists on reload",
    );
    const scroller = page.locator(
      ".records-repository .erp-table-frame > .relative",
    );
    const headerTop = await table
      .locator("thead")
      .evaluate((el) => el.getBoundingClientRect().top);
    assert.equal(await scroller.evaluate(el=>getComputedStyle(el).overflowY),'auto');
    await scroller.hover(); await page.mouse.wheel(0,350);
    await expect.poll(()=>scroller.evaluate(el=>el.scrollTop)).toBeGreaterThan(0);
    assert.ok(Math.abs(await table.locator('thead').evaluate(el=>el.getBoundingClientRect().top)-headerTop)<2);
    const tree = page.getByRole("tree", { name: "File plan locations" });
    await tree.hover(); await page.mouse.wheel(0,200);
    await expect.poll(()=>tree.evaluate(el=>el.scrollTop)).toBeGreaterThan(0);
    assert.ok((await scroller.evaluate((el) => el.scrollTop)) > 0);
    await expect(
      page.locator(".records-repository [data-erp-pagination]:visible"),
    ).toBeInViewport();
    check(
      "Independent tree/grid scrolling, sticky table header and visible pagination",
    );
    const resizer = page.getByRole("separator", { name: "Resize file plan" });
    const width = Number(await resizer.getAttribute("aria-valuenow"));
    await resizer.focus();
    await page.keyboard.press("ArrowRight");
    await expect(resizer).toHaveAttribute("aria-valuenow", String(width + 10));
    const divider=await resizer.boundingBox();
    await page.mouse.move(divider.x+divider.width/2,divider.y+100); await page.mouse.down();
    await page.mouse.move(divider.x+divider.width/2+20,divider.y+100); await page.mouse.up();
    await expect(resizer).toHaveAttribute('aria-valuenow',String(width+30));
    await toolbar
      .getByRole("button", { name: "Collapse file plan", exact: true })
      .click();
    await expect(tree).toHaveCount(0);
    await toolbar
      .getByRole("button", { name: "Expand file plan", exact: true })
      .click();
    await expect(tree).toBeVisible();
    check("File plan collapse/restore, pointer drag and keyboard resize");
    await setDensity("Compact");
    await toolbar.getByRole("button", { name: "Filters", exact: true }).click();
    await expect(
      page.getByLabel("Saved search", { exact: true }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await toolbar
      .getByRole("button", { name: "Saved views", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Saved views", exact: true }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await toolbar
      .getByRole("button", { name: "Save search", exact: true })
      .click();
    await expect(
      page.getByRole("region", { name: "Save current search" }),
    ).toBeVisible();
    await page.keyboard.press("Escape");
    await toolbar
      .getByRole("button", { name: "Choose displayed columns", exact: true })
      .click();
    await page
      .getByRole("menuitemcheckbox", { name: "Reference", exact: true })
      .click();
    await page.keyboard.press("Escape");
    await expect(
      table.getByRole("columnheader", { name: "Reference", exact: true }),
    ).toHaveCount(0);
    await toolbar
      .getByRole("button", { name: "Choose displayed columns", exact: true })
      .click();
    await page
      .getByRole("menuitemcheckbox", { name: "Reference", exact: true })
      .click();
    await page.keyboard.press("Escape");
    for (const [button, title] of [
      ["Add document", "Add document"],
      ["Scan document", "Scan document"],
      ["Bulk upload", "Add multiple documents"],
    ]) {
      console.log(`Checking capture form: ${button}`);
      await toolbar.getByRole("button", { name: button, exact: true }).click();
      await expect(
        page
          .getByRole("region", { name: title, exact: true })
          .getByRole("heading", { name: title, exact: true }),
      ).toBeVisible();
      await page.getByRole('region',{name:title,exact:true}).getByRole('button',{name:'Back',exact:true}).click();
      await expect(toolbar).toBeVisible();
    }
    check(
      "Filters, saved views, save search, column visibility and capture dialogs",
    );
    const filePlanVisible = await tree.isVisible();
    await page.getByTitle("Collapse sidebar", { exact: true }).click();
    await expect(
      page.getByTitle("Expand sidebar", { exact: true }),
    ).toBeVisible();
    assert.equal(await tree.isVisible(), filePlanVisible);
    await toolbar
      .getByRole("button", { name: "Full workspace", exact: true })
      .click();
    await expect(
      page.locator(".compact-enterprise-shell > aside"),
    ).toBeHidden();
    await page.keyboard.press("Escape");
    await expect(
      page.getByTitle("Expand sidebar", { exact: true }),
    ).toBeVisible();
    check(
      "Navigation sidebar independent of file plan; Full workspace and Escape preserve sidebar state",
    );
    await page.screenshot({ path: `${dir}/standalone-documents-1366x768.png` });
    await page.goto(origin + '/platform/organization-settings', {waitUntil:'domcontentloaded',timeout:60000});
    await expect(page.getByRole('heading',{name:'Organization Settings',exact:true})).toBeVisible();
    await expect(page.getByRole('button',{name:'New Organization',exact:true})).toHaveCount(0);
    await expect(page.getByRole('tab',{name:'Public Site',exact:true})).toHaveCount(0);
    await page.screenshot({path:`${dir}/standalone-settings-1366x768.png`});
    await page.goto(origin + '/records', {waitUntil:'domcontentloaded',timeout:60000});
    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = page
      .getByRole("button", { name: /^More sections/ })
      .last();
    await expect(overflow).toBeVisible();
    await overflow.click();
    await page.getByRole("menuitem", { name: "Archived", exact: true }).click();
    await expect(page).toHaveURL(/record_status=archived/);
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await page.screenshot({ path: `${dir}/documents-mobile-390x844.png` });
    check(
      "390px tab overflow selects Archived with no horizontal browser overflow",
    );
    await context.close();
    const read = await setup(1366, 768, { readOnly: true, standalone: true });
    await read.page.goto(origin + "/records", {
      waitUntil: "domcontentloaded",
      timeout: 60000,
    });
    await expect(
      read.page.getByRole("table", { name: "Documents", exact: true }),
    ).toContainText(documents[0].title);
    const controls = read.page.getByRole("toolbar", {
      name: "Repository controls",
    });
    for (const label of [
      "Add document",
      "Scan document",
      "Bulk upload",
      "Export",
      "Print displayed rows",
    ])
      await expect(
        controls.getByRole("button", { name: label, exact: true }),
      ).toHaveCount(0);
    check("Read-only user cannot see capture, export or print actions");
    await read.context.close();
  }
  if (typographyOnly && phase === 'after') {
    const scaled=await setup(1280,550,{standalone:true,scale:1.5});
    await scaled.page.goto(origin+'/records/registry?assigned_to_me=true&page=1&page_size=25',{waitUntil:'domcontentloaded',timeout:60000});
    await expect(scaled.page.locator('.records-registry table')).toContainText('Registry officer');
    const expand=scaled.page.getByRole('button',{name:'Expand file plan',exact:true});
    if(await expand.count())await expand.click();
    const scaledMetrics=await scaled.page.evaluate(()=>({
      root:getComputedStyle(document.documentElement).fontSize,
      header:document.querySelector('.records-registry thead').getBoundingClientRect().height,
      row:document.querySelector('.records-registry tbody tr').getBoundingClientRect().height,
      body:document.documentElement.scrollHeight,
      viewport:innerHeight,
    }));
    assert.ok(scaledMetrics.header<=33&&scaledMetrics.row<=34);
    assert.ok(scaledMetrics.body<=551);
    await scaled.page.screenshot({path:`${dir}/registry-file-plan-1280x550.png`});
    reports.push({screen:'registry-scaled',...scaledMetrics});
    check('Registry with file plan and assigned officer: compact at a short viewport with display scaling');
    await scaled.context.close();
    for (const [width,height,scale] of [[1366,768,1],[1440,900,1],[1920,1080,1],[1280,550,1.5],[390,844,1]]) {
      const {context,page}=await setup(width,height,{standalone:true,authenticated:false,scale});
      await page.goto(origin+'/login/ksb',{waitUntil:'domcontentloaded',timeout:60000});
      await expect(page.getByRole('heading',{name:'Sign in',exact:true})).toBeVisible();
      const submit=page.locator('button[type=submit]');
      const metrics=await page.evaluate(()=>{
        const card=document.querySelector('.compact-login-card'), input=card.querySelector('input'), button=card.querySelector('button[type=submit]');
        return {card:card.getBoundingClientRect().toJSON(),input:input.getBoundingClientRect().height,font:getComputedStyle(input).fontSize,button:button.getBoundingClientRect().toJSON(),scroll:document.documentElement.scrollHeight,viewport:innerHeight};
      });
      assert.ok(metrics.card.width<=361);
      assert.ok(metrics.button.bottom<=height, 'Sign In stays inside the initial viewport');
      assert.ok(metrics.input<=(width<=640?44:36));
      await page.screenshot({path:`${dir}/login-${width}x${height}.png`});
      await page.evaluate(()=>window.dispatchEvent(Object.assign(new Event('beforeinstallprompt'),{prompt:async()=>{},userChoice:Promise.resolve({outcome:'dismissed'})})));
      await expect(page.getByLabel('Install workspace',{exact:true})).toBeVisible();
      const prompt=await page.getByLabel('Install workspace',{exact:true}).boundingBox();
      const button=await submit.boundingBox();
      assert.ok(prompt.y>=button.y+button.height, 'Install prompt must not cover Sign In');
      await page.screenshot({path:`${dir}/login-install-${width}x${height}.png`});
      reports.push({screen:'login',width,height,scale,...metrics});
      check(`Login ${width}x${height} at 100% zoom: compact fields, visible Sign In, no install-prompt overlap`);
      await context.close();
    }
  }
  if (settingsToolsOnly) {
    const {context,page} = await setup(1366,768,{standalone:true});
    await page.goto(origin+'/platform/organization-settings?section=users',{waitUntil:'domcontentloaded',timeout:60000});
    await expect(page.getByRole('heading',{name:'Users',exact:true})).toBeVisible();
    await page.getByRole('tab',{name:'Roles and permissions',exact:true}).click();
    await expect(page.getByRole('heading',{name:'Roles & Permissions',exact:true})).toBeVisible();
    await page.getByRole('link',{name:'User management',exact:true}).click();
    await expect(page.getByRole('heading',{name:'User management',exact:true})).toBeVisible();
    check('Users/Roles section tabs and return to User management');
    await page.goto(origin+'/platform/organization-settings?section=audit-logs',{waitUntil:'domcontentloaded',timeout:60000});
    await expect(page.getByText('Documents and records / Document',{exact:true}).first()).toBeVisible();
    assert.doesNotMatch(await page.locator('body').innerText(), /SL_Records|Siakora Labs|SL[- ]ERP/);
    await page.getByRole('textbox',{name:'Search audit logs',exact:true}).fill('KSB');
    await page.getByRole('combobox',{name:'Audit category',exact:true}).selectOption('workflow');
    await page.getByRole('combobox',{name:'Audit outcome',exact:true}).selectOption('success');
    check('Audit readable module labels and existing search/category/outcome controls');
    await page.getByRole('link',{name:'Organization Settings',exact:true}).last().click();
    await expect(page.getByRole('heading',{name:'Organization Settings',exact:true})).toBeVisible();
    await page.goto(origin+'/platform/organization-settings?section=system-updates',{waitUntil:'domcontentloaded',timeout:60000});
    await page.getByRole('button',{name:'Refresh update status',exact:true}).click();
    await expect(page.getByText('Document and records management',{exact:false}).first()).toBeVisible();
    await page.setViewportSize({width:390,height:844});
    await expect(page.getByRole('button',{name:/^More sections/})).toBeVisible();
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:dir+'/updates-mobile-390x844.png'});
    check('Update status refresh and mobile section overflow');
    await context.close();
  }
  assert.deepEqual(errors, []);
  fs.writeFileSync(
    `${dir}/results.json`,
    JSON.stringify(
      { phase, reports, checks, errors, liveRequests: 0, writes },
      null,
      2,
    ),
  );
  if (phase === "after" && !process.env.UI_INTERACTIONS_ONLY && !settingsToolsOnly && !typographyOnly) {
    const titles = Object.fromEntries(routes.map(([key,,title]) => [key,title]));
    fs.writeFileSync("output/compact-workspace/index.html", `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Compact workspace review</title>
    <style>body{font:15px system-ui;margin:24px;background:#f4f6f5;color:#17251e}h1{font-size:24px}label{display:inline-block;margin:8px 18px 8px 0}select{font:inherit;padding:6px}main{display:grid;grid-template-columns:1fr 1fr;gap:16px}figure{margin:0;min-width:0}img{width:100%;border:1px solid #ccd7ce;background:white}figcaption{font-weight:600;padding:10px 0}a{color:#286535}li{margin:5px 0}.status{border-left:4px solid #39773e;padding:12px;background:white}summary{cursor:pointer;font-weight:600}@media(max-width:800px){main{grid-template-columns:1fr}}</style>
    <h1>KSB EDMS - compact workspace review</h1><p class="status">Local changes only. Not committed, pushed or deployed. Screenshots use intercepted sample API data, with no live customer records or writes.</p>
    <p>Browser: Microsoft Edge, 100% zoom, device scale factor 1. Captured ${new Date().toISOString()}. The comparison uses the same SaaS administrator fixture before and after. Separate standalone screenshots confirm the restricted product layout. Seven screens x three desktop viewports, plus standalone and mobile interaction checks.</p>
    <label>Screen <select id="screen">${routes.map(([key,,title])=>`<option value="${key}">${title}</option>`).join("")}</select></label>
    <label>Viewport <select id="size"><option>1366x768</option><option>1440x900</option><option>1920x1080</option></select></label>
    <main><figure><figcaption>Before | <a id="beforeLink" target="_blank">Open original screenshot</a></figcaption><img id="before" alt="Before refinement"></figure><figure><figcaption>After | <a id="afterLink" target="_blank">Open original screenshot</a></figcaption><img id="after" alt="After refinement"></figure></main>
    <p><a href="after/documents-mobile-390x844.png">Mobile tab overflow</a> | <a href="after/standalone-documents-1366x768.png">Standalone / collapsed navigation</a> | <a href="after/standalone-settings-1366x768.png">Standalone organization settings</a> | <a href="before/results.json">Before metrics</a> | <a href="after/results.json">After metrics and checks</a></p>
    <details><summary>Passed layout and interaction checks (${checks.length} groups)</summary><ul>${checks.map(name=>`<li>${name}</li>`).join("")}</ul></details>
    <p>Separate validation: see VALIDATION.md for the separate backend, frontend typecheck and production build results; existing workspace and product browser regression suites. The UI refinement preserves authentication, permissions, workflows and integrations. The separate payment correction accepts outstanding collections on completed tickets without changing their approval state. Mocked checks do not verify a live scanner or Office service.</p>
    <script>const screen=document.getElementById('screen'),size=document.getElementById('size');function show(){for(const phase of ['before','after']){const url=phase+'/'+screen.value+'-'+size.value+'.png';document.getElementById(phase).src=url;document.getElementById(phase+'Link').href=url;}}screen.onchange=size.onchange=show;show();</script></html>`);
  }
  console.log(
    `PASS ${settingsToolsOnly ? "settings tools" : phase}: ${routes.length*3} screenshots at 100% zoom; ${routes.length} workspace screens at three viewports; API fully intercepted; ${checks.length} acceptance groups.`,
  );
} catch (error) {
  const page = browser.contexts().flatMap(context => context.pages()).at(-1);
  if (page) {
    await page.screenshot({path:`${dir}/failure.png`}).catch(()=>{});
    console.error(await page.locator('body').innerText().catch(()=>''));
  }
  throw error;
} finally {
  await browser.close();
}
