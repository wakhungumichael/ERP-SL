/** Export selected source, never the repository tree. No files are overwritten. */
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const root = path.resolve(fileURLToPath(new URL("../", import.meta.url)));
const manifest = JSON.parse(
  fs.readFileSync(path.join(root, "backend/SL_ERP/products.json"), "utf8"),
);
const printer = ts.createPrinter({ newLine: ts.NewLineKind.LineFeed });
const parse = (name, source) =>
  ts.createSourceFile(
    name,
    source,
    ts.ScriptTarget.Latest,
    true,
    name.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  );
const read = (name) => fs.readFileSync(path.join(root, name), "utf8");
const normalize = (name) => name.replaceAll("\\", "/");
const json = (value) => JSON.stringify(value, null, 2) + "\n";

/** Stylesheets participate in the same dependency closure as JS/TS imports. */
export function stylesheetDependencies(source) {
  const css = source.replace(/\/\*[\s\S]*?\*\//g, "");
  const dependencies = new Set();
  for (const match of css.matchAll(/@import\s+(['"])([^'"]+)\1/g))
    dependencies.add(match[2]);
  for (const match of css.matchAll(
    /url\(\s*(?:"([^"]+)"|'([^']+)'|([^\s)]+))\s*\)/g,
  ))
    dependencies.add(match[1] || match[2] || match[3]);
  return [...dependencies]
    .map((value) => value.split(/[?#]/)[0])
    .filter(Boolean);
}

export function resolveProfile(name, catalog = manifest) {
  const profile = catalog.profiles[name];
  if (!profile) throw new Error(`Unknown product profile: ${name}`);
  const selected = [],
    visiting = new Set();
  function include(slug) {
    if (visiting.has(slug)) throw new Error(`Cyclic dependency: ${slug}`);
    if (selected.includes(slug)) return;
    const item = catalog.modules[slug];
    if (!item) throw new Error(`Unknown product module: ${slug}`);
    visiting.add(slug);
    item.requires.forEach(include);
    visiting.delete(slug);
    selected.push(slug);
  }
  profile.modules.forEach(include);
  return { ...profile, id: name, modules: selected };
}

function identifiers(node) {
  const found = new Set();
  function walk(child) {
    if (ts.isImportDeclaration(child)) return;
    if (ts.isIdentifier(child)) found.add(child.text);
    ts.forEachChild(child, walk);
  }
  walk(node);
  return found;
}

function pruneImports(file) {
  const used = identifiers(file),
    factory = ts.factory;
  const statements = file.statements.flatMap((statement) => {
    if (!ts.isImportDeclaration(statement) || !statement.importClause)
      return [statement];
    const clause = statement.importClause;
    const defaultName =
      clause.name && used.has(clause.name.text) ? clause.name : undefined;
    let bindings = clause.namedBindings;
    if (bindings && ts.isNamedImports(bindings)) {
      bindings = factory.updateNamedImports(
        bindings,
        bindings.elements.filter((item) => used.has(item.name.text)),
      );
      if (!bindings.elements.length) bindings = undefined;
    } else if (bindings && !used.has(bindings.name.text)) bindings = undefined;
    if (!defaultName && !bindings) return [];
    return [
      factory.updateImportDeclaration(
        statement,
        statement.modifiers,
        factory.updateImportClause(
          clause,
          clause.isTypeOnly,
          defaultName,
          bindings,
        ),
        statement.moduleSpecifier,
        statement.attributes,
      ),
    ];
  });
  return factory.updateSourceFile(file, statements);
}

export function productApp(source, profile) {
  if (profile.id === "erp") return source;
  const allowed = [
    ...profile.modules.flatMap((slug) => manifest.modules[slug].ui_prefixes),
    "/home",
    "/login",
    "/documents/scan",
    "/landing",
    "/privacy",
    "/dashboard",
    "/workspace/operations/dashboard",
  ];
  const file = parse("App.tsx", source);
  const result = ts.transform(file, [
    (context) => {
      const visit = (node) => {
        if (ts.isJsxExpression(node)) {
          let excludedDynamicRoute = false;
          const inspect = (child) => {
            if (
              ts.isJsxAttribute(child) &&
              child.name.getText(file) === "path" &&
              child.initializer &&
              ts.isJsxExpression(child.initializer)
            ) {
              const value = child.initializer.expression;
              const prefix =
                value && ts.isTemplateExpression(value)
                  ? value.head.text.replace(/\/$/, "")
                  : null;
              if (
                prefix &&
                !allowed.some(
                  (item) => prefix === item || prefix.startsWith(item + "/"),
                )
              )
                excludedDynamicRoute = true;
            }
            ts.forEachChild(child, inspect);
          };
          inspect(node);
          if (excludedDynamicRoute) return undefined;
        }
        if (
          ts.isJsxElement(node) &&
          node.openingElement.tagName.getText(file) === "Route"
        ) {
          const attribute = node.openingElement.attributes.properties.find(
            (item) =>
              ts.isJsxAttribute(item) && item.name.getText(file) === "path",
          );
          if (attribute && ts.isStringLiteral(attribute.initializer)) {
            const route = attribute.initializer.text;
            if (
              profile.id === "siem" &&
              ["/signing", "/platform/signatures"].includes(route)
            )
              return undefined;
            if (route === "/platform/products") return undefined;
            if (
              ["/dashboard", "/workspace/operations/dashboard"].includes(route)
            ) {
              return ts.factory.updateJsxElement(
                node,
                node.openingElement,
                [
                  ts.factory.createJsxSelfClosingElement(
                    ts.factory.createIdentifier(profile.id === "siem" ? "SiemWorkspace" : profile.id === "signatures" ? "SigningWorkspace" : "RecordsOverview"),
                    undefined,
                    ts.factory.createJsxAttributes([]),
                  ),
                ],
                node.closingElement,
              );
            }
            if (
              route !== "/" &&
              !allowed.some(
                (prefix) => route === prefix || route.startsWith(prefix + "/"),
              )
            )
              return undefined;
          }
        }
        return ts.visitEachChild(node, visit, context);
      };
      return (node) => ts.visitNode(node, visit);
    },
  ]);
  const transformed = pruneImports(result.transformed[0]);
  const output = printer.printFile(transformed);
  result.dispose();
  return output;
}

/** Slice the generated shared client to the actual declarations used by this UI. */
function sliceDeclarations(name, roots) {
  const file = parse(name, read(name)),
    declarations = new Map();
  for (const statement of file.statements) {
    if (ts.isVariableStatement(statement)) {
      for (const item of statement.declarationList.declarations)
        if (ts.isIdentifier(item.name))
          declarations.set(item.name.text, statement);
    } else if (statement.name && ts.isIdentifier(statement.name))
      declarations.set(statement.name.text, statement);
  }
  const included = new Set();
  function include(symbol) {
    const statement = declarations.get(symbol);
    if (!statement || included.has(statement)) return;
    included.add(statement);
    for (const dependency of identifiers(statement)) include(dependency);
  }
  roots.forEach(include);
  const sliced = pruneImports(
    ts.factory.updateSourceFile(
      file,
      file.statements.filter(
        (item) => ts.isImportDeclaration(item) || included.has(item),
      ),
    ),
  );
  return {
    text: printer.printFile(sliced),
    file: sliced,
    exported: roots.filter((item) => declarations.has(item)),
  };
}

export function exportProduct(
  profileName,
  destination,
  { dryRun = false, release = null } = {},
) {
  if (
    release &&
    (!/^[a-f0-9-]{36}$/.test(release.id) ||
      !/^[a-f0-9]{40,64}$/.test(release.source_revision) ||
      !/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(release.version) ||
      !/^[A-Za-z0-9_-]{1,80}$/.test(release.product_code))
  )
    throw new Error("Invalid release provenance.");
  const profile = resolveProfile(profileName);
  // Only profiles with a reviewed migration family and packaging contract ship.
  if (!["erp", "edrms", "signatures", "siem"].includes(profile.id))
    throw new Error(
      "This profile has not passed standalone packaging acceptance.",
    );
  const output = path.resolve(destination);
  const relativeOutput = path.relative(root, output);
  if (
    !relativeOutput ||
    relativeOutput.startsWith("..") ||
    path.isAbsolute(relativeOutput) ||
    !normalize(relativeOutput).startsWith("output/products/")
  ) {
    throw new Error(
      "Product output must be a new directory below output/products/ in this workspace.",
    );
  }
  if (fs.existsSync(output))
    throw new Error(
      "Output already exists. Choose a new release directory; existing releases are never overwritten.",
    );
  let ancestor = path.dirname(output);
  while (!fs.existsSync(ancestor)) ancestor = path.dirname(ancestor);
  const realAncestor = fs.realpathSync(ancestor);
  if (realAncestor !== root && !realAncestor.startsWith(root + path.sep))
    throw new Error("Output parent escapes the workspace through a link.");
  const files = new Map();
  const siemExcludedSources = new Set([
    "backend/Platform_Core/digital_signatures.py",
    "backend/Platform_Core/signature_models.py",
    "backend/Platform_Core/signature_verification.py",
    "backend/Platform_API/modules/platform/digital_signatures.py",
  ]);
  const excludeSiemSource = (name) =>
    profile.id === "siem" && siemExcludedSources.has(name);
  function put(name, contents) {
    name = normalize(name);
    if (name.startsWith("/") || name.split("/").includes(".."))
      throw new Error(`Unsafe export path: ${name}`);
    files.set(
      name,
      Buffer.isBuffer(contents) ? contents : Buffer.from(contents),
    );
  }
  function copy(name) {
    const resolved = fs.realpathSync(path.join(root, name));
    if (!resolved.startsWith(root + path.sep))
      throw new Error(`Source escapes workspace: ${name}`);
    if (fs.lstatSync(path.join(root, name)).isSymbolicLink())
      throw new Error(`Source symlink is not allowed: ${name}`);
    let contents = fs.readFileSync(resolved);
    if (profile.id === "siem") {
      let source = contents.toString("utf8");
      if (name === "backend/Platform_Core/models.py") {
        source = source.replace(
          /^from \.signature_models import DigitalSigningPolicy, DigitalSignatureRequest  # noqa: F401\r?\n/m,
          "",
        );
      }
      if (name === "backend/Platform_API/modules/platform/urls.py") {
        source = source
          .replace(/^from \. import digital_signatures\r?\n/m, "")
          .replace(/^\s*path\("digital-signatures\/.*\r?\n/gm, "");
      }
      contents = source;
    }
    put(name, contents);
  }
  function tree(directory, accept) {
    for (const entry of fs.readdirSync(path.join(root, directory), {
      withFileTypes: true,
    })) {
      const name = normalize(path.join(directory, entry.name));
      if (entry.isSymbolicLink())
        throw new Error(`Source symlink is not allowed: ${name}`);
      if (entry.isDirectory()) {
        if (
          !["__pycache__", "node_modules", "migrations", "management"].includes(
            entry.name,
          )
        )
          tree(name, accept);
      } else if (accept(name)) copy(name);
    }
  }
  const appNames = profile.modules.map((slug) => manifest.modules[slug].app);
  for (const app of ["SL_ERP", "Platform_API", ...appNames]) {
    if (app === "Platform_API") continue;
    tree(
      `backend/${app}`,
      (name) =>
        name.endsWith(".py") &&
        !/(?:^|\/)test[^/]*\.py$/.test(name) &&
        !excludeSiemSource(name),
    );
    if (profile.id === "erp" || ["SL_Signatures", "SL_SIEM"].includes(app)) {
      const migrations = `backend/${app}/migrations`;
      if (fs.existsSync(path.join(root, migrations))) {
        if (profile.id === "siem" && app === "SL_SIEM") {
          for (const entry of fs.readdirSync(path.join(root, migrations))) {
            if (!entry.endsWith(".py")) continue;
            const name = `${migrations}/${entry}`;
            const contents = fs
              .readFileSync(path.join(root, name), "utf8")
              .replaceAll(
                "('Platform_Core', '0085_digital_signatures_menu')",
                "('Platform_Core', '0005_tenant_dashboard_visibility')",
              );
            put(name, contents);
          }
        } else {
          tree(migrations, (name) => name.endsWith(".py"));
        }
      }
    }
  }
  tree(
    "backend/Platform_API",
    (name) =>
      name.endsWith(".py") &&
      !name.includes("/modules/") &&
      !/(?:^|\/)test[^/]*\.py$/.test(name),
  );
  // Only common API helpers and explicitly included module directories.
  for (const entry of fs.readdirSync(
    path.join(root, "backend/Platform_API/modules"),
    { withFileTypes: true },
  )) {
    if (entry.isFile() && entry.name.endsWith(".py"))
      copy(`backend/Platform_API/modules/${entry.name}`);
  }
  const apiModules = new Set(
    profile.modules.map((slug) => manifest.modules[slug].api_module),
  );
  if (profile.id === "erp")
    ["payments", "accounting", "purchases"].forEach((item) =>
      apiModules.add(item),
    );
  for (const name of apiModules)
    tree(
      `backend/Platform_API/modules/${name}`,
      (file) =>
        file.endsWith(".py") &&
        !/(?:^|\/)test[^/]*\.py$/.test(file) &&
        !excludeSiemSource(file),
    );
  const coreCommands = [
    "bootstrap_product",
    "seed_records_roles",
    "seed_workflows",
    "refresh_product_license",
    "product_installation_agent",
  ];
  for (const app of appNames) {
    const commands = `backend/${app}/management/commands`;
    if (!fs.existsSync(path.join(root, commands))) continue;
    for (const name of [
      "__init__",
      ...fs
        .readdirSync(path.join(root, commands))
        .filter((name) => name.endsWith(".py"))
        .map((name) => name.slice(0, -3)),
    ]) {
      if (
        profile.id !== "erp" &&
        app === "Platform_Core" &&
        !["__init__", ...coreCommands].includes(name)
      )
        continue;
      if (
        profile.id !== "erp" &&
        ["seed_records_demo", "adopt_project_documents"].includes(name)
      )
        continue;
      const file = `${commands}/${name}.py`;
      if (fs.existsSync(path.join(root, file))) copy(file);
    }
    put(`backend/${app}/management/__init__.py`, "");
  }
  if (profile.id !== "erp") {
    tree(`backend/product_migrations/${profile.migration_family}${profile.id === "siem" ? "/Platform_Core" : ""}`, (file) =>
      file.endsWith(".py") &&
      !(profile.id === "siem" && /\/000[67]_digital_signatures/.test(file)),
    );
    if (profile.id === "siem") put(`backend/product_migrations/${profile.migration_family}/__init__.py`, "");
    put("backend/product_migrations/__init__.py", "");
  }
  copy("backend/manage.py");
  // Shared development defaults must not become credentials in a client export.
  const settingsSource = files.get("backend/SL_ERP/settings.py").toString();
  put(
    "backend/SL_ERP/settings.py",
    settingsSource.replace(
      /("PASSWORD":\s*os\.getenv\("DB_PASSWORD",\s*)"[^"]*"/,
      '$1""',
    ),
  );
  copy(
    ["edrms", "signatures", "siem"].includes(profile.id)
      ? "deployment/products/edrms-requirements.txt"
      : "backend/requirements.txt",
  );
  if (["edrms", "signatures", "siem"].includes(profile.id)) {
    put(
      "backend/requirements.txt",
      files.get("deployment/products/edrms-requirements.txt"),
    );
    files.delete("deployment/products/edrms-requirements.txt");
  }
  put(
    "backend/SL_ERP/distribution.json",
    json({
      profile: profile.id,
      license_required: true,
      migration_family: profile.migration_family,
      release,
    }),
  );
  put(
    "backend/SL_ERP/products.json",
    json({
      schema_version: 1,
      modules: Object.fromEntries(
        profile.modules.map((slug) => [slug, manifest.modules[slug]]),
      ),
      profiles: { [profile.id]: profile },
    }),
  );

  const clientSymbols = new Set(),
    queued = ["artifacts/erp-ui/src/main.tsx"],
    seen = new Set();
  function resolveImport(from, specifier) {
    let candidate;
    if (specifier.startsWith("@workspace/")) {
      throw new Error(
        `Declare and isolate the workspace dependency before exporting: ${specifier}`,
      );
    }
    if (specifier.startsWith("@/"))
      candidate = "artifacts/erp-ui/src/" + specifier.slice(2);
    else if (specifier.startsWith("@assets/"))
      candidate = "attached_assets/" + specifier.slice(8);
    else if (specifier.startsWith("."))
      candidate = normalize(path.join(path.dirname(from), specifier));
    else return null;
    for (const suffix of [
      "",
      ".ts",
      ".tsx",
      ".js",
      ".json",
      "/index.ts",
      "/index.tsx",
    ]) {
      const name = candidate + suffix;
      if (
        fs.existsSync(path.join(root, name)) &&
        fs.statSync(path.join(root, name)).isFile()
      )
        return name;
    }
    throw new Error(`Missing frontend dependency ${specifier} from ${from}`);
  }
  while (queued.length) {
    const name = queued.pop();
    if (seen.has(name)) continue;
    seen.add(name);
    if (
      profile.id !== "erp" &&
      /\/pages\/(?:projects|crm|hr|procurement|sales|purchases|accounting|weighbridge|transactions|vehicles|customers|ticketing|budgeting|inventory|industry|invoices|payments|reports)\//.test(
        name,
      )
    ) {
      throw new Error(
        `Excluded frontend module reached from shared code: ${name}`,
      );
    }
    let source = read(name);
    if (name === "artifacts/erp-ui/src/lib/product-config.ts") {
      source = `/** Generated installation capabilities; independent of tenant marketing settings. */\nexport const PRODUCT: { profile: string; standalone: boolean; modules: readonly string[] } = ${json({ profile: profile.id, standalone: true, modules: profile.modules })};\nexport const IS_STANDALONE = PRODUCT.standalone;\n`;
    }
    if (name.endsWith("/App.tsx")) source = productApp(source, profile);
    if (/\.[cm]?[jt]sx?$/.test(name)) {
      const file = parse(name, source);
      for (const statement of file.statements) {
        if (
          (ts.isImportDeclaration(statement) ||
            ts.isExportDeclaration(statement)) &&
          statement.moduleSpecifier &&
          ts.isStringLiteral(statement.moduleSpecifier)
        ) {
          const specifier = statement.moduleSpecifier.text;
          if (specifier === "@workspace/api-client-react") {
            for (const item of statement.importClause?.namedBindings
              ?.elements ?? [])
              clientSymbols.add(item.propertyName?.text ?? item.name.text);
          } else {
            const dependency = resolveImport(name, specifier);
            if (dependency) queued.push(dependency);
          }
        }
      }
      // Explicit literal dynamic imports, including the PDF worker URL.
      function walk(node) {
        if (
          ts.isCallExpression(node) &&
          node.expression.kind === ts.SyntaxKind.ImportKeyword &&
          ts.isStringLiteral(node.arguments[0])
        ) {
          const dependency = resolveImport(name, node.arguments[0].text);
          if (dependency) queued.push(dependency);
        }
        ts.forEachChild(node, walk);
      }
      walk(file);
      put(name, source);
    } else {
      if (name.endsWith(".css")) {
        for (const specifier of stylesheetDependencies(source)) {
          const dependency = resolveImport(name, specifier);
          if (dependency) queued.push(dependency);
        }
      }
      copy(name);
    }
  }
  const api = sliceDeclarations("lib/api-client-react/src/generated/api.ts", [
    ...clientSymbols,
  ]);
  const schemaRoots = new Set(
    [...clientSymbols].filter((name) => !api.exported.includes(name)),
  );
  for (const item of api.file.statements) {
    if (
      ts.isImportDeclaration(item) &&
      item.moduleSpecifier.text.includes("api.schemas")
    ) {
      for (const entry of item.importClause?.namedBindings?.elements ?? [])
        schemaRoots.add(entry.propertyName?.text ?? entry.name.text);
    }
  }
  put("lib/api-client-react/src/generated/api.ts", api.text);
  put(
    "lib/api-client-react/src/generated/api.schemas.ts",
    sliceDeclarations("lib/api-client-react/src/generated/api.schemas.ts", [
      ...schemaRoots,
    ]).text,
  );
  for (const name of [
    "lib/api-client-react/src/custom-fetch.ts",
    "lib/api-client-react/package.json",
    "lib/api-client-react/tsconfig.json",
    "tsconfig.base.json",
    "pnpm-workspace.yaml",
    "pnpm-lock.yaml",
    "scripts/check-package-manager.cjs",
    "artifacts/erp-ui/package.json",
    "artifacts/erp-ui/index.html",
    "artifacts/erp-ui/vite.config.ts",
    "artifacts/erp-ui/tsconfig.json",
  ])
    copy(name);
  put(
    "lib/api-client-react/src/index.ts",
    'export * from "./generated/api";\nexport * from "./generated/api.schemas";\nexport * from "./custom-fetch";\n',
  );
  const vite = files
    .get("artifacts/erp-ui/vite.config.ts")
    .toString()
    .replace(
      "alias: {",
      "alias: {\n      '@workspace/api-client-react': path.resolve(import.meta.dirname, '../../lib/api-client-react/src/index.ts'),",
    );
  put("artifacts/erp-ui/vite.config.ts", vite);
  const config = JSON.parse(files.get("artifacts/erp-ui/tsconfig.json"));
  config.compilerOptions.paths["@workspace/api-client-react"] = [
    "../../lib/api-client-react/src/index.ts",
  ];
  put("artifacts/erp-ui/tsconfig.json", json(config));
  const pkg = JSON.parse(read("package.json"));
  pkg.packageManager = "pnpm@10.32.1";
  pkg.scripts = {
    preinstall: pkg.scripts.preinstall,
    build: "pnpm --filter @workspace/erp-ui run build",
    typecheck:
      "pnpm exec tsc -b lib/api-client-react && pnpm --filter @workspace/erp-ui run typecheck",
  };
  put("package.json", json(pkg));
  put(
    "tsconfig.json",
    json({ files: [], references: [{ path: "lib/api-client-react" }] }),
  );
  for (const name of [
    "favicon.svg",
    "Logo.png",
    "robots.txt",
    "sw.js",
    "manifest.webmanifest",
    "help/edrms-operator-guide.html",
  ])
    copy(`artifacts/erp-ui/public/${name}`);
  copy("deployment/products/compose.yml");
  if (profile.id === "siem") copy("deployment/products/compose.siem.yml");
  copy("deployment/products/compose.onlyoffice.yml");
  copy("deployment/products/compose.file-safety.yml");
  copy("deployment/products/onlyoffice.env.example");
  copy("deployment/products/backend.Dockerfile");
  copy("deployment/products/frontend.Dockerfile");
  copy("deployment/nginx/docker.conf");
  copy("docs/PRODUCT_INSTALLATION.md");
  if (profile.id === "siem") {
    copy("docs/SIEM_DRAFT.md");
    copy("docs/WAZUH_INTEGRATION.md");
      copy("scripts/start-wazuh-tunnel.ps1");
      copy("scripts/wazuh-certificates.py");
      copy("scripts/wazuh_public_certificates_remote.py");
  }
  copy("docs/PRODUCT_UPDATES.md");
  if (
    profile.id !== "siem" ||
    profile.modules.includes("digital-signatures")
  )
    copy("docs/DIGITAL_SIGNATURES.md");
  if (profile.modules.includes("digital-signatures")) copy("docs/SIGNING_ENGINE.md");
  copy("docs/EDRMS_STORAGE_AND_LOADING.md");
  copy("docs/CENTRAL_RELEASE_CONTROL.md");
  copy("docs/DEPLOYMENT_SERVERS_AND_LICENSING.md");
  copy("deployment/products/prepare-update.py");
  copy("deployment/products/backup-before-update.py");
  copy("deployment/products/installation-agent.py");
  copy("deployment/products/installation-agent.example.json");
  copy("deployment/products/sl-product-updates.service.example");
  copy("docs/PRODUCT_INTEROPERABILITY.md");
  copy("docs/MODULE_PRODUCT_PACKAGING.md");
  copy("docs/SAAS_PRODUCT_USER_MANUAL.docx");
  copy("docs/contracts/records-exchange-v1.openapi.json");
  put(
    "README.md",
    `# ${profile.name}\n\nStart with [installation](docs/PRODUCT_INSTALLATION.md) and [connecting products](docs/PRODUCT_INTEROPERABILITY.md).\n\nPRODUCT.json contains the selected modules and source file inventory. Configure a new database and a persistent deployment UUID before connecting this installation to another product.\n`,
  );
  put(
    ".dockerignore",
    ".git\n.env\nbackend/.env\n**/node_modules\n**/__pycache__\n**/*.sqlite3\n**/private_records\n**/private_config\n**/media\n",
  );
  put(
    ".env.example",
    `SL_PRODUCT_PROFILE=${profile.id}\nSL_DEPLOYMENT_ID=\nSECRET_KEY=\nDEBUG=false\nALLOWED_HOSTS=localhost,127.0.0.1\nCSRF_TRUSTED_ORIGINS=https://your-product.example\nERP_FRONTEND_URL=https://your-product.example\nRECORDS_PUBLIC_URL=https://your-product.example\nPOSTGRES_DB=sl_${profile.id}\nPOSTGRES_USER=sl_product\nPOSTGRES_PASSWORD=\nRECORDS_ONLYOFFICE_EDITING_ENABLED=false\nRECORDS_ONLYOFFICE_URL=\nRECORDS_ONLYOFFICE_JWT_SECRET=\nRECORDS_ONLYOFFICE_ERP_ORIGIN=\n`,
  );
  // Refuse source leakage and private file types before writing anything.
  put(
    ".env.example",
    files.get(".env.example").toString() +
      "SL_PRODUCT_LICENSE_REQUIRED=true\nSL_PRODUCT_AUTHORITY_ENABLED=false\nSL_LICENSE_PUBLIC_KEY=\nSL_LICENSE_KEY=\nSL_LICENSE_AUTHORITY_URL=\nSL_LICENSE_CERTIFICATE_FILE=/app/backend/private_config/product.license\n" +
      (profile.modules.includes("digital-signatures") ? "SIGNING_CREDENTIAL_KEY=\nSIGNING_MESSAGING_ALLOWED_HOSTS=\nSIGNING_WEBHOOK_ALLOWED_HOSTS=\nSIGNING_LIBREOFFICE_PATH=\nSIGNING_SELF_REGISTRATION=false\nSIGNING_TRIAL_PACKAGE_CODE=starter\n" : ""),
  );
  for (const [name] of files) {
    if (
      /(?:^|\/)(?:\.git|\.env|node_modules|backups|private_records|media)(?:\/|$)/.test(
        name,
      ) ||
      /\.(?:sqlite3?|db|pem|key|log|eml|zip)$/i.test(name)
    )
      throw new Error(`Private path in export: ${name}`);
    if (profile.id !== "erp" && /^backend\/SL_/.test(name) && !["SL_ERP", ...appNames].some(app => name.startsWith(`backend/${app}/`)))
      throw new Error(`Excluded backend source: ${name}`);
  }
  const inventory = [...files]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, contents]) => ({
      path: name,
      bytes: contents.length,
      sha256: crypto.createHash("sha256").update(contents).digest("hex"),
    }));
  put(
    "PRODUCT.json",
    json({
      schema_version: 1,
      product: profile.id,
      name: profile.name,
      modules: profile.modules,
      migration_family: profile.migration_family,
      contract: "sl.records.exchange/1",
      ...(release ? { release } : {}),
      files: inventory,
    }),
  );
  if (!dryRun) {
    fs.mkdirSync(output, { recursive: true });
    for (const [name, contents] of files) {
      const target = path.join(output, name);
      fs.mkdirSync(path.dirname(target), { recursive: true });
      fs.writeFileSync(target, contents, { flag: "wx" });
    }
  }
  return {
    product: profile.id,
    modules: profile.modules,
    files: files.size,
    output,
    dryRun,
  };
}

if (
  process.argv[1] &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  const args = process.argv.slice(2);
  const option = (key) =>
    args.includes(key) ? args[args.indexOf(key) + 1] : undefined;
  const profile = option("--profile"),
    output = option("--output");
  if (!profile || !output)
    throw new Error(
      "Usage: node scripts/export-product.mjs --profile edrms --output output/products/edrms-release [--dry-run]",
    );
  console.log(
    json(
      exportProduct(profile, output, { dryRun: args.includes("--dry-run") }),
    ),
  );
}
