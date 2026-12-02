/** Real configuration and tree components; fixture responses never touch live data. */
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, unlinkSync, rmdirSync, mkdirSync } from "node:fs";
import { resolve, basename } from "node:path";
import { chromium, expect } from "@playwright/test";
const base = process.env.RECORDS_TEST_URL || "https://localhost:5174";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const fixture = mkdtempSync(resolve("artifacts/erp-ui/.records-shared-test-"));
writeFileSync(resolve(fixture, "index.html"), '<html><body><div id="root"></div><script type="module" src="./fixture.tsx"></script></body></html>');
writeFileSync(resolve(fixture, "fixture.tsx"), `
import React from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthContext } from "/src/context/auth-context";
import Configuration from "/src/pages/records/configuration";
import { recordClassificationLabel } from "/src/pages/records/shared";
import "/src/index.css";
const client = new QueryClient({defaultOptions:{queries:{retry:false}}});
const doc = {classification:3,classification_locations:[{id:1,name:"Human resources",code:"HR",parents:[]},{id:2,name:"Finance",code:"FIN",parents:[]},{id:3,name:"Minutes",code:"MIN",parents:[1,2]}]};
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={client}>
  <AuthContext.Provider value={{token:"fixture",user:{id:1,organization_id:1,is_superuser:true}} as any}>
    <main className="p-4"><p aria-label="Shared filing paths">{recordClassificationLabel(doc)}</p><Configuration /></main>
  </AuthContext.Provider></QueryClientProvider>);
`);
let browser;
try {
  browser = await chromium.launch({channel:"chrome",headless:true});
  const context = await browser.newContext({ignoreHTTPSErrors:true,viewport:{width:1440,height:1000}});
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const parents = [{id:1,name:"Human resources",code:"HR",level:"department",parent:null,parents:[],data_class:null},
    {id:2,name:"Finance",code:"FIN",level:"department",parent:null,parents:[],data_class:null}];
  const shared = {id:3,name:"Minutes",code:"MIN",level:"category",parent:1,parents:[1],data_class:10};
  let created = null;
  const serialize = row => ({...row,parent_label:parents.find(parent => parent.id === row.parent)?.name || null,
    parent_labels:row.parents.map(id => parents.find(parent => parent.id === id)),effective_data_class:row.data_class});
  const mutations = [];
  let dropParents = true;
  let misreportParents = false;
  await context.route("**/api/records/**", async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === "POST" || request.method() === "PATCH") {
      const body = request.postDataJSON();
      mutations.push({method:request.method(),path:url.pathname,body});
      if (request.method() === "POST") created = {id:4,parent:null};
      const target = request.method() === "POST" || url.pathname.endsWith("/4/") ? created : shared;
      Object.assign(target,body);
      if (dropParents) target.parents = body.parents.slice(0,1);
      target.parent = target.parents.includes(target.parent) ? target.parent : target.parents[0] || null;
      return route.fulfill({json:{...serialize(target),...(misreportParents ? {parents:body.parents} : {})}});
    }
    if (request.method() !== "GET") throw new Error("Unexpected mutation: "+request.method());
    if (url.pathname.endsWith("/configuration/")) return route.fulfill({json:{classifications:[],"data-classes":[{id:10,name:"Minutes",code:"minutes"}],descriptors:[],fields:[],"retention-schedules":[],numbering:[],users:[],branches:[]}});
    if (url.pathname.endsWith("/configuration/classifications/3/")) return route.fulfill({json:serialize(shared)});
    if (url.pathname.endsWith("/configuration/classifications/4/")) return route.fulfill({json:serialize(created)});
    if (url.pathname.endsWith("/configuration/classifications/")) return route.fulfill({json:{count:created ? 4 : 3,results:[...parents,shared,...(created ? [created] : [])].map(serialize)}});
    if (url.pathname.includes("/choices/classification/")) {
      const q = url.searchParams.get("q")?.toLowerCase() || "";
      const selected = url.searchParams.get("selected_many")?.split(",").map(Number) || [];
      const choices = parents.map(row => ({id:row.id,label:row.code+" — "+row.name}));
      const results = choices.filter(row => row.label.toLowerCase().includes(q));
      return route.fulfill({json:{count:results.length,next:null,results,selected_choices:choices.filter(row => selected.includes(row.id))}});
    }
    if (url.pathname.endsWith("/file-plan/")) {
      const parent = Number(url.searchParams.get("parent"));
      const results = (parent ? shared.parents.includes(parent) ? [shared] : [] : [...parents,...(!shared.parents.length ? [shared] : [])])
        .map(row => ({...row,has_children:shared.parents.includes(row.id)}));
      return route.fulfill({json:{count:results.length,next:null,results}});
    }
    throw new Error("Unexpected API request: "+url.pathname);
  });
  const fixtureUrl = `${base}/${basename(fixture)}/index.html?kind=classifications`;
  await page.goto(fixtureUrl);
  await expect(page.getByLabel("Shared filing paths")).toContainText("Finance / Minutes");
  await expect(page.getByLabel("Shared filing paths")).toContainText("Human resources / Minutes");
  await page.getByRole("button",{name:"Expand Human resources",exact:true}).click();
  await page.getByRole("button",{name:"Minutes",exact:true}).click();
  await page.getByRole("button",{name:"Edit classification",exact:true}).click();
  const dialog = page.getByRole("dialog",{name:"Edit Classifications",exact:true});
  await expect(dialog).toBeVisible();
  const picker = dialog.getByRole("combobox",{name:"Parent classification",exact:true});
  await expect(picker).toHaveText("1 selected");
  await picker.click();
  await expect(page.getByRole("option",{name:"HR — Human resources",exact:true})).toHaveAttribute("aria-checked","true");
  await page.getByRole("combobox",{name:"Search parent classification",exact:true}).fill("Finance");
  await page.getByRole("option",{name:"FIN — Finance",exact:true}).click();
  await expect(picker).toHaveText("2 selected");
  await page.getByRole("button",{name:"Done",exact:true}).click();
  await dialog.getByLabel("Name",{exact:true}).fill("Shared minutes");
  await dialog.getByRole("button",{name:"Save configuration",exact:true}).click();
  await expect.poll(() => mutations.length).toBe(1);
  await expect(dialog.getByRole("alert")).toContainText("Your parent classifications were not all saved");
  await expect(picker).toHaveText("2 selected");
  misreportParents = true;
  await dialog.getByRole("button",{name:"Save configuration",exact:true}).click();
  await expect.poll(() => mutations.length).toBe(2);
  await expect(dialog.getByRole("alert")).toContainText("Your parent classifications were not all saved");
  await expect(dialog.getByRole("button",{name:"Save configuration",exact:true})).toBeEnabled();
  await expect(picker).toHaveText("2 selected");
  dropParents = false;
  misreportParents = false;
  await dialog.getByRole("button",{name:"Save configuration",exact:true}).click();
  await expect(dialog).toHaveCount(0);
  assert.equal(mutations.length,3);
  assert.equal(mutations[0].path,"/api/records/configuration/classifications/3/");
  assert.deepEqual(mutations[0].body.parents,[1,2]);
  assert.equal(mutations[0].body.code,"MIN");
  await page.getByRole("button",{name:"Expand Finance",exact:true}).click();
  await expect(page.getByRole("button",{name:"Shared minutes",exact:true})).toHaveCount(2);
  await page.goto(fixtureUrl);
  await expect(page.getByRole("button",{name:"Shared minutes",exact:true})).toHaveCount(2);
  await page.getByRole("button",{name:"Shared minutes",exact:true}).last().click();
  await expect(page.getByRole("region",{name:"Selected classification"})).toContainText("Human resources; Finance");
  await page.getByRole("button",{name:"Edit classification",exact:true}).click();
  await expect(picker).toHaveText("2 selected");
  await dialog.getByRole("button",{name:"Remove HR — Human resources",exact:true}).click();
  await expect(picker).toHaveText("1 selected");
  await dialog.getByRole("button",{name:"Save configuration",exact:true}).click();
  await expect(dialog).toHaveCount(0);
  assert.deepEqual(mutations[3].body.parents,[2]);
  await expect(page.getByRole("button",{name:"Shared minutes",exact:true})).toHaveCount(1);
  await page.setViewportSize({width:390,height:900});
  await page.getByRole("button",{name:"Edit classification",exact:true}).click();
  await picker.click();
  await page.getByRole("option",{name:"HR — Human resources",exact:true}).click();
  await expect(picker).toHaveText("2 selected");
  await page.getByRole("button",{name:"Done",exact:true}).click();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  mkdirSync("output/records-dropdowns",{recursive:true});
  await page.screenshot({path:"output/records-dropdowns/shared-parents-mobile.png",fullPage:true});
  page.once("dialog",dialog => dialog.accept());
  await dialog.getByRole("button",{name:"Cancel",exact:true}).click();
  await page.setViewportSize({width:1440,height:1000});
  await page.getByRole("button",{name:"List view",exact:true}).click();
  await page.getByRole("button",{name:"Add entry",exact:true}).click();
  const add = page.getByRole("dialog",{name:"Add Classifications",exact:true});
  await add.getByLabel("Name",{exact:true}).fill("New shared minutes");
  await add.getByLabel("Classification code",{exact:true}).fill("NEW-MIN");
  const newPicker = add.getByRole("combobox",{name:"Parent classification",exact:true});
  await newPicker.click();
  await page.getByRole("option",{name:"HR — Human resources",exact:true}).click();
  await page.getByRole("option",{name:"FIN — Finance",exact:true}).click();
  await page.getByRole("button",{name:"Done",exact:true}).click();
  dropParents = true;
  await add.getByRole("button",{name:"Save configuration",exact:true}).click();
  await expect(add.getByRole("alert")).toContainText("Your parent classifications were not all saved");
  await expect(newPicker).toHaveText("2 selected");
  dropParents = false;
  await add.getByRole("button",{name:"Save configuration",exact:true}).click();
  await expect(add).toHaveCount(0);
  assert.deepEqual(mutations.slice(-2).map(item => item.method),["POST","PATCH"]);
  assert.equal(mutations.at(-1).path,"/api/records/configuration/classifications/4/");
  assert.equal(mutations.filter(item => item.method === "POST").length,1);
  assert.deepEqual(created.parents,[1,2]);
  assert.deepEqual(errors,[]);
  console.log("PASS: classification editor detects lost parents in save/readback, retains selections on failure, persists across page reload, reopens both parents, and supports removal/mobile layout.");
} finally {
  await browser?.close();
  unlinkSync(resolve(fixture,"index.html"));
  unlinkSync(resolve(fixture,"fixture.tsx"));
  rmdirSync(fixture);
}
