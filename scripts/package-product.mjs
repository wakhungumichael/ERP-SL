/** One entry point: select source, verify the isolated product, archive inventory. */
import path from "node:path";
import fs from "node:fs";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { exportProduct } from "./export-product.mjs";

const root = path.resolve(fileURLToPath(new URL("../", import.meta.url)));
const args = process.argv.slice(2);
for (let index = 0; index < args.length; index += 2) {
  if (
    ![
      "--profile",
      "--output",
      "--release-id",
      "--version",
      "--source-revision",
      "--product-code",
    ].includes(args[index]) ||
    !args[index + 1] ||
    args[index + 1].startsWith("--")
  ) {
    throw new Error(
      "Usage: node scripts/package-product.mjs --profile edrms --output output/products/edrms-release",
    );
  }
}
const value = (key) => args[args.indexOf(key) + 1];
if (!args.includes("--profile") || !args.includes("--output"))
  throw new Error("Specify --profile and a new --output directory.");
const output = path.resolve(value("--output")),
  archive = output + ".zip";
if (fs.existsSync(archive))
  throw new Error("Archive already exists. Choose a new release name.");
const provenanceArgs = [
  "--release-id",
  "--version",
  "--source-revision",
  "--product-code",
];
if (
  provenanceArgs.some((key) => args.includes(key)) &&
  !provenanceArgs.every((key) => args.includes(key))
)
  throw new Error("Specify all release provenance fields together.");
const release = args.includes("--release-id")
  ? {
      id: value("--release-id"),
      version: value("--version"),
      source_revision: value("--source-revision"),
      product_code: value("--product-code"),
    }
  : null;
console.log(
  JSON.stringify(
    exportProduct(value("--profile"), output, { release }),
    null,
    2,
  ),
);
const verification = spawnSync(
  process.execPath,
  [path.join(root, "scripts/verify-product.mjs"), output],
  { cwd: root, stdio: "inherit", windowsHide: true },
);
if (verification.error || verification.status !== 0)
  throw new Error(
    "Product verification failed; no release archive was created.",
  );
const python =
  process.env.PRODUCT_PYTHON ||
  path.join(
    root,
    ".venv",
    process.platform === "win32" ? "Scripts" : "bin",
    process.platform === "win32" ? "python.exe" : "python",
  );
const code = `import hashlib,json,sys,zipfile
from pathlib import Path
root=Path(sys.argv[1]).resolve(); archive=Path(sys.argv[2]).resolve()
manifest=json.loads((root/'PRODUCT.json').read_text(encoding='utf-8'))
with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED) as bundle:
 for item in [*manifest['files'],{'path':'PRODUCT.json'}]:
  name=item['path']; source=(root/name).resolve()
  if not source.is_relative_to(root) or (root/name).is_symlink(): raise ValueError('Unsafe archive path')
  data=source.read_bytes()
  if 'sha256' in item and hashlib.sha256(data).hexdigest()!=item['sha256']: raise ValueError('Source changed after verification')
  info=zipfile.ZipInfo(name); info.compress_type=zipfile.ZIP_DEFLATED
  bundle.writestr(info,data)
print('Verified product archive: '+str(archive))
`;
const zipped = spawnSync(python, ["-c", code, output, archive], {
  cwd: root,
  encoding: "utf8",
  windowsHide: true,
});
if (zipped.error || zipped.status !== 0)
  throw new Error(`Archive failed: ${zipped.stderr || zipped.error}`);
console.log(zipped.stdout.trim());
