import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { mock } from "node:test";
import {
  resolveProfile,
  productApp,
  exportProduct,
  stylesheetDependencies,
} from "./export-product.mjs";

assert.deepEqual(
  stylesheetDependencies(`
  /* @import './unused.css'; */
  @import './compact.css';
  @import url("./nested.css");
  @import 'tailwindcss';
  .icon { background: url(../icons/folder.svg#icon); }
  @font-face { src: url('./fonts/workspace.woff2?v=1'); }
`),
  [
    "./compact.css",
    "tailwindcss",
    "./nested.css",
    "../icons/folder.svg",
    "./fonts/workspace.woff2",
  ],
);

assert.deepEqual(resolveProfile("edrms").modules, ["platform-core", "records"]);
assert.deepEqual(resolveProfile("siem").modules, ["platform-core", "siem"]);
const siemApp = productApp(fs.readFileSync("artifacts/erp-ui/src/App.tsx", "utf8"), resolveProfile("siem"));
const siemMenuSource = fs.readFileSync("artifacts/erp-ui/src/pages/siem/navigation.ts", "utf8");
const siemMenu = JSON.parse(siemMenuSource.split(" = ")[1].trim().replace(/;$/, ""));
assert.deepEqual(siemMenu.map(section => section.title), ["Overview", "Security operations", "Endpoint management", "Threat & vulnerability", "Security monitoring", "Compliance & assurance", "Reports & analytics", "Training & support", "Configurations"]);
assert.equal(siemMenu.flatMap(section => section.items).length, 30);
for (const section of siemMenu) for (const item of section.items) {
  assert.ok(siemApp.includes(`path="${item.path}"`), `Missing packaged SIEM menu destination: ${item.path}`);
}
assert.match(siemApp, /path="\/siem"/);
assert.match(siemApp, /path="\/dashboard"><SiemWorkspace/);
assert.doesNotMatch(siemApp, /from ["']@\/pages\/(records|signing|weighbridge)\//);
const siemPreview = exportProduct("siem", `output/products/siem-contract-${crypto.randomUUID()}`, {dryRun: true});
assert.equal(siemPreview.dryRun, true);
assert.deepEqual(resolveProfile("signatures").modules, ["platform-core", "digital-signatures"]);
const signingPreview = exportProduct("signatures", `output/products/signing-contract-${crypto.randomUUID()}`, {dryRun: true});
assert.equal(signingPreview.dryRun, true);
const signingApp = productApp(fs.readFileSync("artifacts/erp-ui/src/App.tsx", "utf8"), resolveProfile("signatures"));
assert.match(signingApp, /path="\/signing"/);
assert.match(signingApp, /path="\/dashboard"><SigningWorkspace/);
assert.doesNotMatch(signingApp, /from ["']@\/pages\/records\//);
assert.throws(() => resolveProfile("unknown"), /Unknown product profile/);
assert.throws(
  () =>
    resolveProfile("cycle", {
      profiles: { cycle: { modules: ["a"] } },
      modules: { a: { requires: ["b"] }, b: { requires: ["a"] } },
    }),
  /Cyclic dependency/,
);
assert.throws(
  () =>
    resolveProfile("missing", {
      profiles: { missing: { modules: ["a"] } },
      modules: {},
    }),
  /Unknown product module/,
);
assert.throws(
  () => exportProduct("edrms", "backend/product-overwrite"),
  /new directory below output/,
);
const app = productApp(
  fs.readFileSync("artifacts/erp-ui/src/App.tsx", "utf8"),
  resolveProfile("edrms"),
);
// Shared organization settings must survive route pruning for self-hosted
// profiles, including the selected Metrix module composition. This checks
// routing only and does not enable or bypass standalone packaging acceptance.
for (const profile of [resolveProfile('edrms'), { id: 'metrix', modules: ['platform-core', 'sales', 'crm', 'inventory', 'hr-payroll', 'weighbridge'] }]) {
  const sharedApp = productApp(fs.readFileSync('artifacts/erp-ui/src/App.tsx', 'utf8'), profile);
  assert.match(sharedApp, /path="\/platform\/organization-settings"/);
  assert.match(sharedApp, /<OrganizationSettings\s*\//);
}
assert.doesNotMatch(
  app,
  /from ["']@\/pages\/(?:hr|projects|accounting|weighbridge|procurement|crm|sales)\//,
);
assert.match(app, /path="\/dashboard"><RecordsOverview\s*\//);
assert.doesNotMatch(app, /path=\{`\/hr\//);
const output = `output/products/export-contract-${crypto.randomUUID()}`;
const preview = exportProduct("edrms", output, { dryRun: true });
assert.equal(preview.dryRun, true);
assert.equal(fs.existsSync(output), false);
// A new clean build snapshot has no output directory yet; its existing
// workspace root is a valid parent, while a linked outside parent still fails.
const originalExists = fs.existsSync.bind(fs);
const outputParents = [path.resolve("output"), path.resolve("output/products")];
const freshParents = mock.method(fs, "existsSync", (target) =>
  outputParents.includes(path.resolve(target)) ? false : originalExists(target),
);
try {
  assert.equal(exportProduct("edrms", output, { dryRun: true }).dryRun, true);
} finally {
  freshParents.mock.restore();
}
const provenance = {
  id: crypto.randomUUID(),
  product_code: "client-edrms",
  version: "1.0.0",
  source_revision: "a".repeat(40),
};
const result = exportProduct("edrms", output, { release: provenance });
const manifest = JSON.parse(
  fs.readFileSync(path.join(output, "PRODUCT.json"), "utf8"),
);
assert.equal(result.files, manifest.files.length + 1);
assert.deepEqual(manifest.release, provenance);
const runtime = JSON.parse(
  fs.readFileSync(
    path.join(output, "backend/SL_ERP/distribution.json"),
    "utf8",
  ),
);
assert.deepEqual(runtime.release, provenance);
assert.equal(runtime.migration_family, "edrms");
const clientProduct = fs.readFileSync(
  path.join(output, "artifacts/erp-ui/src/lib/product-config.ts"),
  "utf8",
);
assert.match(clientProduct, /"standalone": true/);
assert.match(clientProduct, /"profile": "edrms"/);
assert.match(app, /path="\/platform\/system-updates"/);
for (const file of [
  "docs/PRODUCT_UPDATES.md",
  "docs/DIGITAL_SIGNATURES.md",
  "docs/EDRMS_STORAGE_AND_LOADING.md",
  "backend/Platform_Core/digital_signatures.py",
  "backend/Platform_Core/signature_models.py",
  "backend/Platform_Core/signature_verification.py",
  "backend/Platform_Core/malware.py",
  "backend/Platform_API/modules/platform/digital_signatures.py",
  "backend/product_migrations/edrms/Platform_Core/0006_digital_signatures.py",
  "backend/product_migrations/edrms/Platform_Core/0007_digital_signatures_menu.py",
  "backend/product_migrations/edrms/SL_Records/0004_document_browse_indexes.py",
  "artifacts/erp-ui/src/components/documents/digital-signatures.tsx",
  "artifacts/erp-ui/src/pages/platform/signatures.tsx",
  "docs/CENTRAL_RELEASE_CONTROL.md",
  "docs/DEPLOYMENT_SERVERS_AND_LICENSING.md",
  "deployment/products/compose.onlyoffice.yml",
  "deployment/products/onlyoffice.env.example",
  "deployment/products/prepare-update.py",
  "deployment/products/backup-before-update.py",
  "backend/product_migrations/edrms/Platform_Core/0003_product_updates.py",
  "artifacts/erp-ui/src/pages/platform/system-updates.tsx",
  "artifacts/erp-ui/src/components/erp/workspace/compact-workspace.tsx",
  "artifacts/erp-ui/src/components/erp/workspace/compact-workspace.css",
  "artifacts/erp-ui/src/lib/system-labels.ts",
]) {
  assert.equal(fs.existsSync(path.join(output, file)), true, file);
}
for (const entry of manifest.files) {
  assert.doesNotMatch(
    entry.path,
    /(?:^|\/)(?:\.git|\.env|private_records|backups|media|node_modules)(?:\/|$)/,
  );
  assert.doesNotMatch(entry.path, /^backend\/SL_(?!ERP\/|Records\/)/);
}
assert.equal(fs.existsSync(path.join(output, "backend/SL_Projects")), false);
assert.equal(
  fs.existsSync(path.join(output, "artifacts/erp-ui/src/pages/hr")),
  false,
);
assert.equal(fs.existsSync(path.join(output, "backend/.env")), false);
assert.equal(
  JSON.parse(
    fs.readFileSync(
      path.join(output, "backend/SL_ERP/distribution.json"),
      "utf8",
    ),
  ).license_required,
  true,
);
assert.equal(
  fs.existsSync(
    path.join(
      output,
      "backend/Platform_Core/management/commands/refresh_product_license.py",
    ),
  ),
  true,
);
assert.equal(
  fs.existsSync(
    path.join(
      output,
      "backend/Platform_Core/management/commands/product_release_worker.py",
    ),
  ),
  false,
);
assert.equal(
  fs.existsSync(
    path.join(output, "artifacts/erp-ui/src/pages/platform/products.tsx"),
  ),
  false,
);
assert.doesNotMatch(
  fs.readFileSync(path.join(output, "backend/SL_ERP/settings.py"), "utf8"),
  /slabs321/,
);
assert.throws(() => exportProduct("edrms", output), /already exists/);
const siemOutput = `output/products/siem-export-contract-${crypto.randomUUID()}`;
exportProduct("siem", siemOutput);
const siemManifest = JSON.parse(
  fs.readFileSync(path.join(siemOutput, "PRODUCT.json"), "utf8"),
);
const siemFiles = new Set(siemManifest.files.map((item) => item.path));
assert.equal(siemFiles.has("backend/Platform_Core/signature_models.py"), false);
assert.equal(
  siemFiles.has(
    "backend/product_migrations/edrms/Platform_Core/0006_digital_signatures.py",
  ),
  false,
);
assert.equal(
  siemFiles.has(
    "backend/product_migrations/edrms/Platform_Core/0007_digital_signatures_menu.py",
  ),
  false,
);
assert.equal(siemFiles.has("docs/DIGITAL_SIGNATURES.md"), false);
assert.equal(
  [...siemFiles].some((file) => /^backend\/.*(?:signature|signing)/i.test(file)),
  false,
);
assert.doesNotMatch(
  fs.readFileSync(
    path.join(siemOutput, "backend/Platform_Core/models.py"),
    "utf8",
  ),
  /signature_models/,
);
assert.doesNotMatch(
  fs.readFileSync(
    path.join(siemOutput, "backend/Platform_API/modules/platform/urls.py"),
    "utf8",
  ),
  /digital_signatures|digital-signatures/,
);
assert.doesNotMatch(
  fs.readFileSync(path.join(siemOutput, "artifacts/erp-ui/src/App.tsx"), "utf8"),
  /import (?:DigitalSignatures|SigningWorkspace)|<Route path="(?:\/platform\/signatures|\/signing)"/,
);
console.log(
  "PASS: dependency closure, unknown modules and cycles, safe output boundary, dynamic route stripping, product dashboard, dry run, excluded source/private files and immutable releases.",
);
