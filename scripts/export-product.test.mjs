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
console.log(
  "PASS: dependency closure, unknown modules and cycles, safe output boundary, dynamic route stripping, product dashboard, dry run, excluded source/private files and immutable releases.",
);
