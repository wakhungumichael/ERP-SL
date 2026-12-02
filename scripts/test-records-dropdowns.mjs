/** Isolated component acceptance: all API responses are intercepted fixtures. */
import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync, unlinkSync, rmdirSync, mkdirSync } from "node:fs";
import { resolve, basename } from "node:path";
import { chromium, expect } from "@playwright/test";

const base = process.env.RECORDS_TEST_URL || "https://localhost:5174";
assert.ok(["localhost", "127.0.0.1"].includes(new URL(base).hostname));
const fixture = mkdtempSync(resolve("artifacts/erp-ui/.records-dropdown-test-"));
writeFileSync(resolve(fixture, "index.html"), '<html><body><div id="root"></div><script type="module" src="./fixture.tsx"></script></body></html>');
writeFileSync(resolve(fixture, "fixture.tsx"), `
import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthContext } from "/src/context/auth-context";
import { Pick, MetadataInputs } from "/src/pages/records/shared";
import { SearchChoice } from "/src/pages/records/experience";
import "/src/index.css";
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
function Fixture() {
  const [local, setLocal] = useState("");
  const [parent, setParent] = useState("45");
  const [location, setLocation] = useState("");
  const [metadata, setMetadata] = useState({});
  return <main className="mx-auto grid max-w-xl gap-4 p-4">
    <form onSubmit={event => { event.preventDefault(); document.querySelector("output").textContent = new FormData(event.currentTarget).get("template"); }}>
      <Pick label="Document template" name="template" value={local} onChange={setLocal} optional={false}
        choices={Array.from({length:130}, (_,i) => ({value:i+1,label:"Template "+String(i).padStart(3,"0")}))} />
      <button type="submit">Check form value</button><output />
    </form>
    <SearchChoice kind="classification" label="Parent classification" value={parent} exclude="99" onChange={setParent} />
    <SearchChoice kind="classification" source="file-plan" label="File plan location" value={location} onChange={setLocation} />
    <MetadataInputs values={metadata} onChange={setMetadata} fields={[{code:"subject",name:"Subject",field_type:"lookup",required:false,condition:{},parent:null,
      options:Array.from({length:60},(_,i)=>({value:String(i),label:"Subject "+i}))}]} />
  </main>;
}
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={client}><AuthContext.Provider value={{token:"fixture",user:{id:1,organization_id:1}} as any}><Fixture /></AuthContext.Provider></QueryClientProvider>);
`);
let browser;
try {
  browser = await chromium.launch({ channel: "chrome", headless: true });
  const context = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1280, height: 900 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const requests = [];
  let failNext = false;
  await context.route("**/api/records/**", async route => {
    const url = new URL(route.request().url());
    requests.push(url);
    if (failNext) { failNext = false; return route.fulfill({status:500,json:{detail:"Choice service temporarily unavailable"}}); }
    const q = url.searchParams.get("q")?.toLowerCase() || "";
    const pageNumber = Number(url.searchParams.get("page") || 1);
    const all = Array.from({length:45}, (_,i) => ({id:i+1,label:"P"+String(i).padStart(3,"0")+" — Parent "+String(i).padStart(3,"0")}));
    const rows = all.filter(row => row.label.toLowerCase().includes(q));
    const start = (pageNumber-1)*20;
    const selected = all.find(row => String(row.id) === (url.searchParams.get("selected") || url.searchParams.get("selected_choice"))) || null;
    return route.fulfill({json:{count:rows.length,next:start+20 < rows.length ? "?page="+(pageNumber+1) : null,selected,results:rows.slice(start,start+20)}});
  });
  await page.goto(`${base}/${basename(fixture)}/index.html`);
  const local = page.getByRole("combobox", {name:"Document template", exact:true});
  await local.focus();
  await page.keyboard.press("ArrowDown");
  await page.getByRole("combobox", {name:"Search document template", exact:true}).fill("Template 129");
  await expect(page.getByRole("option")).toHaveCount(1);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(local).toHaveText("Template 129");
  await page.getByRole("button", {name:"Check form value"}).click();
  await expect(page.locator("output")).toHaveText("130");
  await local.click();
  await expect(page.getByRole("option")).toHaveCount(130);
  await page.keyboard.press("Escape");
  await expect(local).toBeFocused();
  await local.click();
  await page.getByRole("combobox", {name:"Search document template",exact:true}).fill("missing-template");
  await expect(page.getByText("No matching choices.", {exact:true})).toBeVisible();
  await page.keyboard.press("Escape");

  const parent = page.getByRole("combobox", {name:"Parent classification",exact:true});
  await expect(parent).toHaveText("P044 — Parent 044");
  await parent.click();
  await expect(page.getByText("20 of 45 available", {exact:true})).toBeVisible();
  await page.getByRole("button", {name:"Load more choices"}).click();
  await expect(page.getByText("40 of 45 available", {exact:true})).toBeVisible();
  await expect(page.getByRole("option", {name:"P000 — Parent 000",exact:true})).toBeAttached();
  await expect(page.getByRole("option", {name:"P039 — Parent 039",exact:true})).toBeAttached();
  await page.getByRole("button", {name:"Load more choices"}).click();
  await expect(page.getByText("45 of 45 available", {exact:true})).toBeVisible();
  await expect(page.getByRole("button", {name:"Load more choices"})).toHaveCount(0);
  await page.getByRole("combobox", {name:"Search parent classification",exact:true}).fill("Parent 044");
  await expect(page.getByText("1 of 1 available", {exact:true})).toBeVisible();
  await page.getByRole("option", {name:"P044 — Parent 044",exact:true}).click();
  await expect(parent).toHaveText("P044 — Parent 044");
  await parent.click();
  await page.getByRole("option", {name:"Not set",exact:true}).click();
  await expect(parent).toHaveText("Not set");

  const location = page.getByRole("combobox", {name:"File plan location",exact:true});
  await location.click();
  failNext = true;
  await page.getByRole("combobox", {name:"Search file plan location",exact:true}).fill("Parent 043");
  await expect(page.getByRole("alert")).toContainText("Choice service temporarily unavailable");
  await page.getByRole("button", {name:"Retry",exact:true}).click();
  await expect(page.getByText("1 of 1 available", {exact:true})).toBeVisible();
  await page.getByRole("option", {name:"P043 — Parent 043",exact:true}).click();
  await expect(location).toHaveText("P043 — Parent 043");
  assert.ok(requests.some(url => url.pathname.includes("file-plan") && url.searchParams.get("scope") === "all"));
  assert.ok(requests.filter(url => url.pathname.includes("choices")).every(url => url.searchParams.get("exclude") === "99"));

  await page.setViewportSize({width:390,height:844});
  await page.getByRole("combobox", {name:"Subject",exact:true}).click();
  await page.getByRole("combobox", {name:"Search subject",exact:true}).fill("Subject 59");
  await page.getByRole("option", {name:"Subject 59",exact:true}).click();
  await expect(page.getByRole("combobox", {name:"Subject",exact:true})).toHaveText("Subject 59");
  await location.click();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
  await expect(page.getByRole("listbox", {name:"File plan location",exact:true})).toBeVisible();
  const bounds = await page.getByRole("listbox", {name:"File plan location",exact:true}).boundingBox();
  assert.ok(bounds.height <= 301);
  assert.ok(bounds.x >= 0 && bounds.x+bounds.width <= 391);
  mkdirSync("output/records-dropdowns", {recursive:true});
  await page.screenshot({path:"output/records-dropdowns/mobile.png"});
  assert.deepEqual(errors, []);
  console.log("PASS: local and metadata search, keyboard selection, form value, 45-choice paging, remote search, selected labels, clear, retry, scoped requests and mobile bounds.");
} finally {
  await browser?.close();
  unlinkSync(resolve(fixture,"index.html"));
  unlinkSync(resolve(fixture,"fixture.tsx"));
  rmdirSync(fixture);
}
