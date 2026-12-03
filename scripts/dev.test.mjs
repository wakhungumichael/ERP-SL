import assert from "node:assert/strict";
import net from "node:net";
import { setTimeout as delay } from "node:timers/promises";
import test from "node:test";
import {
  checkPort,
  findPython,
  developmentTls,
  parseOptions,
  parseListenerPids,
  preparePorts,
  supervise,
} from "./dev.mjs";

async function freePort() {
  const server = net.createServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return port;
}

async function waitForPort(port) {
  for (let attempt = 0; attempt < 100; attempt++) {
    const listening = await new Promise((resolve) => {
      const socket = net.connect(port, "127.0.0.1");
      socket.once("connect", () => {
        socket.destroy();
        resolve(true);
      });
      socket.once("error", () => resolve(false));
    });
    if (listening) return;
    await delay(50);
  }
  throw new Error(`Service on ${port} did not start.`);
}

const server = (port) => ({
  name: `fixture ${port}`,
  command: process.execPath,
  args: [
    "-e",
    `require('node:net').createServer(s=>s.end()).listen(${port},'127.0.0.1')`,
  ],
});

test("local Office TLS is reused, explicit certificates win, and partial TLS settings fail", () => {
  assert.equal(developmentTls({ env: {}, exists: () => false }), null);
  const local = developmentTls({
    env: {},
    workspace: "/repo",
    exists: () => true,
  });
  assert.match(local.cert, /onlyoffice\.crt$/);
  assert.match(local.key, /onlyoffice\.key$/);
  assert.equal(local.localOffice, true);
  assert.equal(
    developmentTls({ env: {}, exists: (p) => p.endsWith(".crt") }),
    null,
  );
  assert.deepEqual(
    developmentTls({
      env: {
        VITE_LOCAL_HTTPS_CERT: "/custom/cert",
        VITE_LOCAL_HTTPS_KEY: "/custom/key",
      },
      exists: () => true,
    }),
    { cert: "/custom/cert", key: "/custom/key", localOffice: false },
  );
  assert.throws(
    () => developmentTls({ env: { VITE_LOCAL_HTTPS_CERT: "/custom/cert" } }),
    /Set both/,
  );
});

test("Python selection supports Windows and Linux virtualenv layouts", () => {
  assert.match(
    findPython({
      platform: "win32",
      workspace: "/repo",
      env: {},
      exists: (candidate) => candidate.endsWith("python.exe"),
    }),
    /Scripts[\\/]python.exe$/,
  );
  assert.match(
    findPython({
      platform: "linux",
      workspace: "/repo",
      env: {},
      exists: (candidate) => candidate.endsWith("bin/python"),
    }),
    /\.venv[\\/]bin[\\/]python$/,
  );
  assert.equal(
    findPython({ env: { DEV_PYTHON: "/custom/python" }, exists: () => false }),
    "/custom/python",
  );
  assert.throws(
    () => findPython({ env: {}, exists: () => false }),
    /virtual environment not found/,
  );
});

test("invalid and conflicting ports fail before launching any service", () => {
  assert.equal(parseOptions([]).replace, true);
  assert.equal(parseOptions(["--no-replace"]).replace, false);
  for (const args of [
    ["--backend-port", "0"],
    ["--frontend-port", "65536"],
    ["--backend-port", "text"],
    ["--backend-port", "5173"],
    ["--unknown"],
  ]) {
    assert.throws(() => parseOptions(args));
  }
  assert.equal(
    parseOptions(["--backend-port", "8000", "--migrate"]).backendPort,
    8000,
  );
});

test("listener discovery matches exact ports, listening sockets and IPv4/IPv6", () => {
  const windows = `
  TCP  127.0.0.1:5173  0.0.0.0:0  LISTENING  101
  TCP  [::1]:5173  [::]:0  LISTENING  101
  TCP  127.0.0.1:15173  0.0.0.0:0  LISTENING  102
  TCP  127.0.0.1:5173  127.0.0.1:9000  ESTABLISHED  103
  TCP  0.0.0.0:8080  0.0.0.0:0  LISTENING  104`;
  assert.deepEqual(parseListenerPids(windows, 5173, "win32"), [101]);
  assert.deepEqual(parseListenerPids(windows, 8080, "win32"), [104]);
  assert.deepEqual(
    parseListenerPids(
      'LISTEN 0 128 [::1]:5173 [::]:* users:(("node",pid=105,fd=1))',
      5173,
      "ss",
    ),
    [105],
  );
  assert.deepEqual(
    parseListenerPids(
      'LISTEN 0 128 *:15173 *:* users:(("node",pid=106,fd=1))',
      5173,
      "ss",
    ),
    [],
  );
  assert.deepEqual(
    parseListenerPids("107\n107\n108\n", 5173, "darwin"),
    [107, 108],
  );
});

test("occupied ports are reported without terminating the existing service", async (t) => {
  const existing = net.createServer();
  await new Promise((resolve) => existing.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve) => existing.close(resolve)));
  await assert.rejects(
    checkPort(existing.address().port, "--backend-port"),
    /unavailable.*--backend-port PORT/,
  );
  assert.ok(existing.listening);
  await assert.rejects(
    preparePorts([existing.address().port], { replace: false }),
    /unavailable/,
  );
  assert.ok(existing.listening);
  await assert.rejects(
    preparePorts([existing.address().port], { log: () => {} }),
    /protected process/,
  );
  assert.ok(existing.listening);
});

test("IPv6 localhost listeners also block startup instead of leaving a stale localhost server", async (t) => {
  const existing = net.createServer();
  try {
    await new Promise((resolve, reject) => {
      existing.once("error", reject);
      existing.listen({ port: 0, host: "::1", ipv6Only: true }, resolve);
    });
  } catch (error) {
    if (["EAFNOSUPPORT", "EADDRNOTAVAIL"].includes(error.code))
      return t.skip("IPv6 is unavailable");
    throw error;
  }
  t.after(() => new Promise((resolve) => existing.close(resolve)));
  await assert.rejects(checkPort(existing.address().port), /unavailable/);
});

test(
  "restart releases selected listeners and their descendants, leaving other ports running",
  { timeout: 30000 },
  async (t) => {
    const [port, childPort, unrelated] = [
      await freePort(),
      await freePort(),
      await freePort(),
    ];
    const descendant = `require('node:net').createServer(s=>s.end()).listen(${childPort},'127.0.0.1')`;
    const parent = `require('node:net').createServer(s=>s.end()).listen(${port},'127.0.0.1');require('node:child_process').spawn(process.execPath,['-e',${JSON.stringify(descendant)}],{stdio:'ignore',windowsHide:true})`;
    const tree = {
      name: "existing reloader",
      command: process.execPath,
      args: ["-e", parent],
    };
    const runner = supervise([tree], { log: () => {} });
    const other = supervise([server(unrelated)], { log: () => {} });
    t.after(() => runner.stop());
    t.after(() => other.stop());
    await Promise.all([port, childPort, unrelated].map(waitForPort));
    await preparePorts([port], { log: () => {} });
    await Promise.all([port, childPort].map(checkPort));
    await waitForPort(unrelated);
    const replacement = supervise([server(port)], { log: () => {} });
    t.after(() => replacement.stop());
    await waitForPort(port);
  },
);

test(
  "stopping the launcher releases both service ports",
  { timeout: 15000 },
  async (t) => {
    const ports = [await freePort(), await freePort()];
    const runner = supervise(ports.map(server), { log: () => {} });
    t.after(() => runner.stop());
    await Promise.all(ports.map(waitForPort));
    assert.equal(await runner.stop(), 0);
    assert.equal(await runner.done, 0);
    await Promise.all(ports.map(checkPort));
  },
);

test(
  "a service failure stops its sibling and preserves the failing exit code",
  { timeout: 15000 },
  async (t) => {
    const port = await freePort();
    const failing = {
      name: "failure",
      command: process.execPath,
      args: ["-e", "setTimeout(()=>process.exit(7),1000)"],
    };
    const runner = supervise([server(port), failing], { log: () => {} });
    t.after(() => runner.stop());
    await waitForPort(port);
    assert.equal(await runner.done, 7);
    await checkPort(port);
  },
);

test(
  "an exited service's reloader descendants are stopped too",
  { timeout: 15000 },
  async (t) => {
    const port = await freePort();
    // Keep cleanup independent of the supervisor so a regression cannot leak a fixture.
    t.after(
      () =>
        new Promise((resolve) => {
          const socket = net.connect(port, "127.0.0.1");
          socket.once("connect", () => socket.end("stop"));
          socket.once("error", resolve);
          socket.once("close", resolve);
        }),
    );
    const descendant = `const server=require('node:net').createServer(s=>s.once('data',()=>process.exit(0)));server.listen(${port},'127.0.0.1',()=>process.send('ready'))`;
    const parent = `const child=require('node:child_process').spawn(process.execPath,['-e',${JSON.stringify(descendant)}],{stdio:['ignore','ignore','ignore','ipc'],windowsHide:true});child.once('message',()=>process.exit(7))`;
    const runner = supervise(
      [
        {
          name: "reloader fixture",
          command: process.execPath,
          args: ["-e", parent],
        },
      ],
      { log: () => {} },
    );
    t.after(() => runner.stop());
    assert.equal(await runner.done, 7);
    await checkPort(port);
  },
);
