#!/usr/bin/env node
/** Run Django and Vite together, without shell-specific activation or quoting. */
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const ui = path.join(root, "artifacts", "erp-ui");

export function parseOptions(args) {
  const options = {
    backendPort: 8080,
    frontendPort: 5173,
    migrate: false,
    dryRun: false,
    help: false,
  };
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === "--migrate") options.migrate = true;
    else if (arg === "--dry-run") options.dryRun = true;
    else if (arg === "--help" || arg === "-h") options.help = true;
    else if (arg === "--backend-port" || arg === "--frontend-port") {
      const value = args[++i];
      if (
        !/^\d+$/.test(value || "") ||
        Number(value) < 1 ||
        Number(value) > 65535
      ) {
        throw new Error(`${arg} needs a port between 1 and 65535.`);
      }
      options[arg === "--backend-port" ? "backendPort" : "frontendPort"] =
        Number(value);
    } else
      throw new Error(
        `Unknown option: ${arg}. Use --help for available options.`,
      );
  }
  if (options.backendPort === options.frontendPort)
    throw new Error("Backend and frontend ports must be different.");
  return options;
}

export function findPython({
  platform = process.platform,
  env = process.env,
  workspace = root,
  exists = existsSync,
} = {}) {
  if (env.DEV_PYTHON) return env.DEV_PYTHON;
  const relative =
    platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"];
  const paths = platform === "win32" ? path.win32 : path.posix;
  const candidates = [
    ...(env.VIRTUAL_ENV ? [paths.join(env.VIRTUAL_ENV, ...relative)] : []),
    ...[".venv", "venv"].map((dir) => paths.join(workspace, dir, ...relative)),
  ];
  const python = candidates.find(exists);
  if (!python)
    throw new Error(
      "Python virtual environment not found. Create .venv and install the backend dependencies first, or set DEV_PYTHON to your Python executable.",
    );
  return python;
}

export async function checkPort(port, option) {
  await new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", (error) =>
      reject(
        new Error(
          `Port ${port} is unavailable (${error.code}). Stop the process using it or choose a different port${option ? ` with ${option} PORT` : ""}.`,
        ),
      ),
    );
    server.listen(port, "127.0.0.1", () => server.close(resolve));
  });
}

/** Supervise whole child process trees, including Django's autoreloader. */
export function supervise(
  services,
  { log = console.log, env = process.env } = {},
) {
  const children = [];
  let stopping = false;
  let resolveDone;
  const done = new Promise((resolve) => {
    resolveDone = resolve;
  });
  let stopPromise;

  function stop(code = 0) {
    if (stopPromise) return stopPromise;
    stopping = true;
    stopPromise = (async () => {
      await Promise.all(
        children.map(async (child) => {
          if (!child.pid) return;
          if (process.platform === "win32") {
            await new Promise((resolve, reject) => {
              const killer = spawn(
                "taskkill.exe",
                ["/PID", String(child.pid), "/T", "/F"],
                { stdio: "ignore", windowsHide: true },
              );
              killer.once("error", reject);
              killer.once("exit", (code) => {
                if (
                  code &&
                  child.exitCode === null &&
                  child.signalCode === null
                )
                  reject(
                    new Error(`Could not stop process tree ${child.pid}.`),
                  );
                else resolve();
              });
            });
          } else {
            try {
              process.kill(-child.pid, "SIGTERM");
            } catch (error) {
              if (error.code !== "ESRCH") throw error;
            }
          }
        }),
      );
      // Bound shutdown if a child ignores SIGTERM. Windows taskkill already kills its tree.
      await Promise.all(
        children.map(
          (child) =>
            new Promise((resolve) => {
              if (
                child.exitCode !== null ||
                child.signalCode !== null ||
                !child.pid
              )
                return resolve();
              const timeout = setTimeout(() => {
                if (process.platform !== "win32") {
                  try {
                    process.kill(-child.pid, "SIGKILL");
                  } catch {
                    /* already gone */
                  }
                }
                resolve();
              }, 3000);
              child.once("exit", () => {
                clearTimeout(timeout);
                resolve();
              });
            }),
        ),
      );
      resolveDone(code);
      return code;
    })().catch((error) => {
      console.error(`[dev] ${error.message}`);
      // Also release direct child handles if Windows denies tree termination.
      for (const child of children)
        if (child.exitCode === null && child.signalCode === null) child.kill();
      resolveDone(1);
      return 1;
    });
    return stopPromise;
  }

  for (const service of services) {
    log(`[dev] Starting ${service.name}...`);
    const child = spawn(service.command, service.args, {
      cwd: service.cwd || root,
      env: { ...env, ...service.env },
      stdio: "inherit",
      detached: process.platform !== "win32",
      windowsHide: true,
    });
    children.push(child);
    child.once("error", (error) => {
      if (!stopping) {
        console.error(`[dev] ${service.name}: ${error.message}`);
        void stop(1);
      }
    });
    child.once("exit", (code, signal) => {
      if (!stopping) {
        log(
          `[dev] ${service.name} exited (${signal || code}). Stopping both services.`,
        );
        void stop(code || 1);
      }
    });
  }
  return { done, stop, children };
}

export async function main(args = process.argv.slice(2)) {
  const options = parseOptions(args);
  if (options.help) {
    console.log(`Start the ERP backend and frontend (Windows and Linux):
  node scripts/dev.mjs [options]
  pnpm dev [options]
  npm run dev:all:reporting -- [options]

dev, dev:all and dev:all:reporting start the same Django/Vite stack.
Reporting is served by Django; Redis and Celery remain separate services.

Options:
  --backend-port PORT   Django port (default 8080)
  --frontend-port PORT  Vite port (default 5173)
  --migrate             Apply configured database migrations before startup
  --dry-run             Show the launch plan without starting services
  --help                Show this help

Reads backend/.env through Django. Uses the active Python virtual environment,
then .venv or venv at the repository root. DEV_PYTHON overrides the executable.
Press Ctrl+C once to stop both services.`);
    return 0;
  }
  const python = findPython();
  let vite;
  try {
    const require = createRequire(path.join(ui, "package.json"));
    vite = path.join(
      path.dirname(require.resolve("vite/package.json")),
      "bin",
      "vite.js",
    );
  } catch {
    throw new Error(
      "Frontend dependencies are missing. Run pnpm install at the repository root first.",
    );
  }
  const backendUrl = `http://127.0.0.1:${options.backendPort}`;
  const frontendUrl = `http://127.0.0.1:${options.frontendPort}`;
  const services = [
    {
      name: "Django backend",
      command: python,
      args: ["manage.py", "runserver", `127.0.0.1:${options.backendPort}`],
      cwd: path.join(root, "backend"),
      env: { PYTHONUNBUFFERED: "1", ERP_FRONTEND_URL: frontendUrl },
    },
    {
      name: "Vite frontend",
      command: process.execPath,
      args: [
        vite,
        "--config",
        "vite.config.ts",
        "--host",
        "127.0.0.1",
        "--port",
        String(options.frontendPort),
        "--strictPort",
      ],
      cwd: ui,
      env: {
        PORT: String(options.frontendPort),
        BASE_PATH: "/",
        VITE_API_BASE_URL: backendUrl,
      },
    },
  ];
  if (options.dryRun) {
    for (const service of services)
      console.log(
        `${service.name}: ${JSON.stringify([service.command, ...service.args])}\n  directory: ${service.cwd}`,
      );
    if (options.migrate)
      console.log("Database migrations will run before startup.");
    return 0;
  }
  await Promise.all([
    checkPort(options.backendPort, "--backend-port"),
    checkPort(options.frontendPort, "--frontend-port"),
  ]);
  if (options.migrate) {
    console.log("[dev] Applying database migrations...");
    const result = spawnSync(python, ["manage.py", "migrate", "--noinput"], {
      cwd: path.join(root, "backend"),
      stdio: "inherit",
    });
    if (result.error) throw result.error;
    if (result.status !== 0) return result.status || 1;
  }
  console.log(
    `[dev] Frontend: ${frontendUrl}\n[dev] Backend:  ${backendUrl}\n[dev] Admin:    ${backendUrl}/admin/\n[dev] Press Ctrl+C once to stop both services.`,
  );
  const runner = supervise(services);
  const interrupt = () => {
    void runner.stop(0);
  };
  process.on("SIGINT", interrupt);
  process.on("SIGTERM", interrupt);
  try {
    return await runner.done;
  } finally {
    process.off("SIGINT", interrupt);
    process.off("SIGTERM", interrupt);
  }
}

if (
  process.argv[1] &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
) {
  try {
    process.exitCode = await main();
  } catch (error) {
    console.error(`[dev] ${error.message}`);
    process.exitCode = 1;
  }
}
