/** Verify an export without resolving application source from the master tree. */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = path.resolve(fileURLToPath(new URL("../", import.meta.url)));
const args = process.argv.slice(2),
  supplied = args[0];
if (!supplied)
  throw new Error(
    "Usage: node scripts/verify-product.mjs output/products/edrms-release [--backend-only]",
  );
const output = fs.realpathSync(path.resolve(supplied));
if (!output.startsWith(path.join(root, "output", "products") + path.sep))
  throw new Error("Verification requires an export under output/products.");
const manifest = JSON.parse(
  fs.readFileSync(path.join(output, "PRODUCT.json"), "utf8"),
);
const inventory = new Set([
  "PRODUCT.json",
  ...manifest.files.map((item) => item.path),
]);
for (const item of manifest.files) {
  const target = path.resolve(output, item.path);
  if (
    !target.startsWith(output + path.sep) ||
    fs.lstatSync(target).isSymbolicLink()
  )
    throw new Error(`Unsafe inventory path: ${item.path}`);
  const contents = fs.readFileSync(target);
  if (
    contents.length !== item.bytes ||
    crypto.createHash("sha256").update(contents).digest("hex") !== item.sha256
  )
    throw new Error(`Inventory mismatch: ${item.path}`);
}
function inspect(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const target = path.join(directory, entry.name),
      relative = path.relative(output, target).replaceAll("\\", "/");
    if (entry.isSymbolicLink()) throw new Error(`Unexpected link: ${relative}`);
    if (entry.isDirectory()) inspect(target);
    else if (!inventory.has(relative))
      throw new Error(`Uninventoried file: ${relative}`);
  }
}
inspect(output);
const qa = path.join(
  root,
  "output",
  "product-verification",
  `${manifest.product}-${crypto.randomUUID()}`,
);
fs.mkdirSync(qa, { recursive: true });
const python =
  process.env.PRODUCT_PYTHON ||
  path.join(
    root,
    ".venv",
    process.platform === "win32" ? "Scripts" : "bin",
    process.platform === "win32" ? "python.exe" : "python",
  );
const env = {
  ...process.env,
  SL_PRODUCT_PROFILE: manifest.product,
  SL_PRODUCT_LICENSE_REQUIRED: "false",
  DJANGO_SETTINGS_MODULE: "product_validation_settings",
  PYTHONPATH: qa,
  PYTHONDONTWRITEBYTECODE: "1",
  PYTHONIOENCODING: "utf-8",
  SL_DEPLOYMENT_ID: crypto.randomUUID(),
  DATABASE_URL: `sqlite:///${path.join(qa, "database.sqlite3").replaceAll("\\", "/")}`,
  RECORDS_STORAGE_ROOT: path.join(qa, "records"),
  SECRET_KEY: crypto.randomBytes(40).toString("hex"),
  DEBUG: "true",
  ALLOWED_HOSTS: "localhost,127.0.0.1,testserver",
};
fs.writeFileSync(
  path.join(qa, "product_validation_settings.py"),
  `from SL_ERP.settings import *\nPASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]\nEMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"\nMEDIA_ROOT = ${JSON.stringify(path.join(qa, "media"))}\n`,
);
fs.copyFileSync(
  path.join(root, manifest.product === "siem" ? "backend/SL_SIEM/tests.py" : "backend/Platform_Core/test_product_distribution.py"),
  path.join(qa, "product_contract_tests.py"),
);
if (manifest.product === "siem") {
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_connections.py"), path.join(qa, "product_connection_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_tls.py"), path.join(qa, "product_tls_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_account_setup.py"), path.join(qa, "product_account_setup_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_ingestion.py"), path.join(qa, "product_ingestion_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_inventory.py"), path.join(qa, "product_inventory_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_continuous.py"), path.join(qa, "product_continuous_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_analysis.py"), path.join(qa, "product_analysis_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_vulnerabilities.py"), path.join(qa, "product_vulnerability_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_reporting.py"), path.join(qa, "product_reporting_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_sca.py"), path.join(qa, "product_sca_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_operations.py"), path.join(qa, "product_operations_tests.py"));
  fs.copyFileSync(path.join(root, "backend/SL_SIEM/test_endpoint_management.py"), path.join(qa, "product_management_tests.py"));
}
function run(command, parameters, cwd, environment = env) {
  const result = spawnSync(command, parameters, {
    cwd,
    env: environment,
    encoding: "utf8",
    windowsHide: true,
    maxBuffer: 20 * 1024 * 1024,
  });
  const text = `${result.stdout || ""}${result.stderr || ""}`;
  fs.appendFileSync(
    path.join(qa, "validation.log"),
    `\n${parameters.join(" ")}\n${text}`,
  );
  if (result.error || result.status !== 0)
    throw new Error(
      `${parameters.join(" ")} failed:\n${text}\n${result.error || ""}`,
    );
  console.log(text.trim());
}
const backend = path.join(output, "backend");
run(python, ["manage.py", "check"], backend);
run(python, ["manage.py", "makemigrations", "--check", "--dry-run"], backend);
run(python, ["manage.py", "migrate", "--noinput"], backend);
// Verify the shipped runtime blocks an unlicensed installation, independently
// of the explicit licence bypass used for the functional acceptance tests.
run(
  python,
  [
    "manage.py",
    "shell",
    "-c",
    "from django.test import Client; response=Client().get('/api/records/documents/'); assert response.status_code == 402, response.status_code; assert response.json()['code'] == 'PRODUCT_LICENSE_REQUIRED'; print('Unlicensed product requests correctly blocked.')",
  ],
  backend,
  {
    ...env,
    SL_PRODUCT_LICENSE_REQUIRED: "true",
    SL_LICENSE_CERTIFICATE_FILE: path.join(qa, "missing.license"),
  },
);
run(
  python,
    ["manage.py", "test", "product_contract_tests", ...(manifest.product === "siem" ? ["product_connection_tests", "product_tls_tests", "product_account_setup_tests", "product_ingestion_tests", "product_inventory_tests", "product_continuous_tests", "product_analysis_tests", "product_vulnerability_tests", "product_reporting_tests", "product_sca_tests", "product_operations_tests", "product_management_tests"] : []), "--noinput", "--verbosity=1"],
  backend,
);
const links = [];
if (!args.includes("--backend-only")) {
  try {
    for (const name of [
      "node_modules",
      "artifacts/erp-ui/node_modules",
      "lib/api-client-react/node_modules",
    ]) {
      const target = path.join(output, name),
        original = path.join(root, name);
      if (fs.existsSync(target))
        throw new Error(`Verification will not replace ${name}`);
      fs.symlinkSync(
        original,
        target,
        process.platform === "win32" ? "junction" : "dir",
      );
      links.push(target);
    }
    const ui = path.join(output, "artifacts/erp-ui");
    const config = JSON.parse(
      fs.readFileSync(path.join(ui, "tsconfig.json"), "utf8"),
    );
    fs.writeFileSync(
      path.join(qa, "tsconfig.json"),
      JSON.stringify(
        {
          extends: path.join(ui, "tsconfig.json"),
          include: [path.join(ui, "src/**/*")],
          references: [],
          compilerOptions: {
            incremental: false,
            // This temporary config lives outside the UI workspace. pnpm does
            // not hoist Vite to the repository root on a clean Linux install.
            types: config.compilerOptions.types.map((name) =>
              name === "vite/client"
                ? path.join(ui, "node_modules/vite/client.d.ts")
                : name,
            ),
            paths: {
              "@/*": [path.join(ui, "src/*")],
              "@workspace/api-client-react": [
                path.join(output, "lib/api-client-react/src/index.ts"),
              ],
            },
            typeRoots: [
              path.join(ui, "node_modules/@types"),
              path.join(root, "node_modules/@types"),
            ],
          },
        },
        null,
        2,
      ),
    );
    run(
      process.execPath,
      [
        path.join(root, "node_modules/typescript/bin/tsc"),
        "-p",
        path.join(qa, "tsconfig.json"),
        "--noEmit",
      ],
      output,
    );
    const vite = path.join(
      root,
      "artifacts/erp-ui/node_modules/vite/bin/vite.js",
    );
    const masterRoot = root.replaceAll("\\", "/") + "/";
    const exportRoot = output.replaceAll("\\", "/") + "/";
    fs.writeFileSync(
      path.join(qa, "vite.config.mts"),
      `import config from ${JSON.stringify(path.join(ui, "vite.config.ts").replaceAll("\\", "/"))};\nexport default {...config, plugins: [...config.plugins, {name:'product-source-boundary',buildEnd(){for(const moduleId of this.getModuleIds()){const id=moduleId.replaceAll('\\\\','/');if(id.startsWith(${JSON.stringify(masterRoot)})&&!id.startsWith(${JSON.stringify(exportRoot)})&&!id.includes('/node_modules/'))throw new Error('Master application source leaked into product build: '+id)}}}]};\n`,
    );
    run(
      process.execPath,
      [
        vite,
        "build",
        "--config",
        path.join(qa, "vite.config.mts"),
        "--outDir",
        path.join(qa, "frontend-dist"),
      ],
      output,
      { ...env, REPL_ID: "" },
    );
  } finally {
    for (const target of links.reverse()) {
      if (
        !target.startsWith(output + path.sep) ||
        !fs.lstatSync(target).isSymbolicLink()
      )
        throw new Error(
          "Refusing to remove an unexpected validation dependency path.",
        );
      fs.unlinkSync(target);
    }
  }
}
inspect(output);
const result = {
  product: manifest.product,
  files: manifest.files.length,
  backend: "passed",
  frontend: args.includes("--backend-only") ? "not run" : "passed",
  application_source: "export only",
  log: path.join(qa, "validation.log"),
};
fs.writeFileSync(path.join(qa, "result.json"), JSON.stringify(result, null, 2));
console.log(JSON.stringify(result, null, 2));
