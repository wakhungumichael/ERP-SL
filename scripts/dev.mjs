#!/usr/bin/env node
/** Run Django and Vite together, without shell-specific activation or quoting. */
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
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
    replace: true,
  };
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === "--migrate") options.migrate = true;
    else if (arg === "--dry-run") options.dryRun = true;
    else if (arg === "--no-replace") options.replace = false;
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

/** Reuse the local Office certificate without copying keys or changing backend/.env. */
export function developmentTls({
  env = process.env,
  workspace = root,
  exists = existsSync,
} = {}) {
  const cert = env.VITE_LOCAL_HTTPS_CERT;
  const key = env.VITE_LOCAL_HTTPS_KEY;
  if (Boolean(cert) !== Boolean(key))
    throw new Error(
      "Set both VITE_LOCAL_HTTPS_CERT and VITE_LOCAL_HTTPS_KEY for local HTTPS.",
    );
  if (cert && key) return { cert, key, localOffice: false };
  const localCert = path.join(
    workspace,
    ".local",
    "onlyoffice",
    "data",
    "certs",
    "onlyoffice.crt",
  );
  const localKey = path.join(
    workspace,
    ".local",
    "onlyoffice",
    "data",
    "certs",
    "onlyoffice.key",
  );
  if (exists(localCert) && exists(localKey))
    return { cert: localCert, key: localKey, localOffice: true };
  return null;
}

export async function checkPort(port, option) {
  for (const host of ["127.0.0.1", "::1"])
    await new Promise((resolve, reject) => {
      const server = net.createServer();
      server.once("error", (error) => {
        if (
          host === "::1" &&
          ["EAFNOSUPPORT", "EADDRNOTAVAIL"].includes(error.code)
        )
          return resolve();
        reject(
          Object.assign(
            new Error(
              `Port ${port} is unavailable (${error.code}). Stop the process using it or choose a different port${option ? ` with ${option} PORT` : ""}.`,
            ),
            { code: error.code },
          ),
        );
      });
      server.listen(port, host, () => server.close(resolve));
    });
}

export function parseListenerPids(output, port, platform = process.platform) {
  const pids = new Set();
  for (const line of output.split(/\r?\n/)) {
    if (platform === "win32") {
      const fields = line.trim().split(/\s+/);
      if (
        fields[0] === "TCP" &&
        fields[1]?.endsWith(`:${port}`) &&
        fields[3] === "LISTENING"
      )
        pids.add(Number(fields[4]));
    } else if (platform === "ss") {
      const fields = line.trim().split(/\s+/);
      if (fields[0] === "LISTEN" && fields[3]?.endsWith(`:${port}`))
        for (const match of line.matchAll(/pid=(\d+)/g))
          pids.add(Number(match[1]));
    } else if (/^\d+$/.test(line.trim())) pids.add(Number(line.trim()));
  }
  return [...pids].filter((pid) => Number.isSafeInteger(pid) && pid > 0);
}

function commandOutput(command, args, allowEmpty = false) {
  const result = spawnSync(command, args, {
    encoding: "utf8",
    windowsHide: true,
    timeout: 10000,
  });
  if (result.error) throw result.error;
  if (
    result.status !== 0 &&
    !(allowEmpty && result.status === 1 && !result.stderr?.trim())
  )
    throw new Error(
      `${command} failed while checking development ports: ${result.stderr?.trim() || result.status}`,
    );
  return result.stdout;
}

export function listenerPids(port) {
  if (process.platform === "win32")
    return parseListenerPids(
      commandOutput("netstat.exe", ["-ano", "-p", "tcp"]),
      port,
    );
  try {
    return parseListenerPids(
      commandOutput(
        "lsof",
        ["-nP", `-iTCP:${port}`, "-sTCP:LISTEN", "-t"],
        true,
      ),
      port,
    );
  } catch (error) {
    if (error.code !== "ENOENT" || process.platform !== "linux") throw error;
    return parseListenerPids(commandOutput("ss", ["-ltnp"]), port, "ss");
  }
}

async function stopExistingTree(pid) {
  if (pid <= 4 || pid === process.pid || pid === process.ppid)
    throw new Error(
      `Refusing to terminate protected process ${pid}. Choose different development ports.`,
    );
  if (process.platform === "win32") {
    commandOutput("taskkill.exe", ["/PID", String(pid), "/T", "/F"]);
    return;
  }
  // An existing server might not be a process-group leader. Find only its own descendants.
  const processes = commandOutput("ps", ["-eo", "pid=,ppid="])
    .trim()
    .split(/\r?\n/)
    .map((line) => line.trim().split(/\s+/).map(Number));
  const tree = new Set([pid]);
  for (let previous = 0; previous !== tree.size;) {
    previous = tree.size;
    for (const [child, parent] of processes)
      if (tree.has(parent)) tree.add(child);
  }
  if (tree.has(process.pid) || tree.has(process.ppid))
    throw new Error(
      `Process ${pid} owns this terminal. Stop it in its original terminal instead.`,
    );
  const signal = (value) => {
    for (const child of [...tree].reverse()) {
      try {
        process.kill(child, value);
      } catch (error) {
        if (error.code !== "ESRCH") throw error;
      }
    }
  };
  signal("SIGTERM");
  await delay(500);
  signal("SIGKILL");
}

/** Replace listeners only on the two explicitly configured development ports. */
export async function preparePorts(
  ports,
  { replace = true, log = console.log } = {},
) {
  for (const port of new Set(ports)) {
    try {
      await checkPort(port);
      continue;
    } catch (error) {
      if (!replace || error.code !== "EADDRINUSE") throw error;
    }
    const owners = listenerPids(port);
    if (!owners.length)
      throw new Error(
        `Cannot identify the listener on port ${port}. Stop it manually or use another port.`,
      );
    for (const pid of owners) {
      // Another listener's process tree may already have released this port.
      if (!listenerPids(port).includes(pid)) continue;
      log(`[dev] Stopping existing listener on port ${port} (PID ${pid})...`);
      await stopExistingTree(pid);
    }
    let released = false;
    for (let attempt = 0; attempt < 30; attempt++) {
      try {
        await checkPort(port);
        released = true;
        break;
      } catch (error) {
        if (error.code !== "EADDRINUSE") throw error;
      }
      await delay(100);
    }
    if (!released)
      throw new Error(
        `Port ${port} was not released. No replacement server was started.`,
      );
  }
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
  --no-replace          Fail on occupied ports instead of stopping their listeners
  --dry-run             Show the launch plan without starting services
  --help                Show this help

Reads backend/.env through Django. Uses the active Python virtual environment,
then .venv or venv at the repository root. DEV_PYTHON overrides the executable.
Existing listeners on the selected ports are stopped before startup.
Press Ctrl+C once to stop all development services.`);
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
  const tls = developmentTls();
  const frontendUrl = `${tls ? "https://localhost" : "http://127.0.0.1"}:${options.frontendPort}`;
  const services = [
    {
      name: "Django backend",
      command: python,
      args: ["manage.py", "runserver", `127.0.0.1:${options.backendPort}`],
      cwd: path.join(root, "backend"),
      env: {
        PYTHONUNBUFFERED: "1",
        ERP_FRONTEND_URL: frontendUrl,
        ...(tls?.localOffice
          ? {
              RECORDS_PUBLIC_URL: frontendUrl,
              RECORDS_ONLYOFFICE_ERP_ORIGIN: `https://host.docker.internal:${options.frontendPort}`,
            }
          : {}),
      },
    },
    {
      name: "Vite frontend",
      command: process.execPath,
      args: [
        vite,
        "--config",
        "vite.config.ts",
        "--configLoader",
        "runner",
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
        ...(tls
          ? { VITE_LOCAL_HTTPS_CERT: tls.cert, VITE_LOCAL_HTTPS_KEY: tls.key }
          : {}),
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
    console.log(
      options.replace
        ? "Existing listeners on the selected ports will be stopped."
        : "Occupied ports will block startup.",
    );
    console.log(`Frontend: ${frontendUrl}`);
    return 0;
  }
  // Check schema before stopping a working stack. Never silently run migrations.
  if (!options.migrate) {
    const result = spawnSync(python, ["manage.py", "migrate", "--check"], {
      cwd: path.join(root, "backend"),
      stdio: "inherit",
      windowsHide: true,
    });
    if (result.error) throw result.error;
    if (result.status !== 0)
      throw new Error(
        "Database check failed. If an error appears above, fix the database connection first. Otherwise, pending migrations are likely: run node scripts/dev.mjs --migrate, or inspect them with the project's manage.py migrate --plan.",
      );
  }
  await preparePorts([options.backendPort, options.frontendPort], {
    replace: options.replace,
  });
  const inspection = spawnSync(python, ["manage.py", "shell", "-c",
    "from django.conf import settings; print('RECORDS_WORKER_ENABLED' if 'SL_Records' in settings.INSTALLED_APPS and (settings.RECORDS_CLAMD_HOST or settings.RECORDS_MALWARE_SCANNER) else 'RECORDS_WORKER_DISABLED')"], {
    cwd: path.join(root, "backend"), encoding: "utf8", windowsHide: true,
  });
  if (inspection.status === 0 && inspection.stdout.includes("RECORDS_WORKER_ENABLED")) {
    services.push({name:"Records file inspection", command:python,
      args:["manage.py","records_inspection_worker"], cwd:path.join(root,"backend"),
      env:{PYTHONUNBUFFERED:"1"}});
  }
  if (options.migrate) {
    console.log("[dev] Applying database migrations...");
    const result = spawnSync(python, ["manage.py", "migrate", "--noinput"], {
      cwd: path.join(root, "backend"),
      stdio: "inherit",
    });
    if (result.error) throw result.error;
    if (result.status !== 0) return result.status || 1;
  }
  const siem = spawnSync(python, ["manage.py", "shell", "-c",
    "from django.conf import settings; print('SIEM_WORKER_ENABLED' if 'SL_SIEM' in settings.INSTALLED_APPS else 'SIEM_WORKER_DISABLED')"], {
    cwd: path.join(root, "backend"), encoding: "utf8", windowsHide: true,
  });
  if (siem.status === 0 && siem.stdout.includes("SIEM_WORKER_ENABLED")) {
    services.push({name:"Wazuh background sync", command:python,
      args:["manage.py","siem_wazuh_worker"], cwd:path.join(root,"backend"),
      env:{PYTHONUNBUFFERED:"1"}});
      services.push({name:"SIEM scheduled reports", command:python,
        args:["manage.py","siem_report_worker"], cwd:path.join(root,"backend"),
        env:{PYTHONUNBUFFERED:"1"}});
  }
  console.log(
    `[dev] Frontend: ${frontendUrl}\n[dev] Backend:  ${backendUrl}\n[dev] Admin:    ${backendUrl}/admin/\n[dev] Press Ctrl+C once to stop all development services.`,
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
