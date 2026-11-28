const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { randomUUID } = require("node:crypto");
const test = require("node:test");
const ts = require("typescript");

function load(name, dependencies, globals = {}) {
  const file = path.join(__dirname, "../src/lib", name + ".ts");
  const code = ts.transpileModule(fs.readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const context = { exports: {}, require: (key) => {
    assert.ok(Object.hasOwn(dependencies, key), key);
    return dependencies[key];
  }, process: { env: {} }, Error, SyntaxError, FormData, AbortController, setTimeout, clearTimeout, ...globals };
  vm.runInNewContext(code, context);
  return context.exports;
}

function nativeDisk() {
  return {
    value: null,
    async getValueWithKeyAsync() { return this.value; },
    async setValueWithKeyAsync(value) { this.value = value; },
    async deleteValueWithKeyAsync() { this.value = null; },
  };
}

function client(disk, fetch) {
  const platform = { Platform: { OS: "android" } };
  const api = load("api", { "react-native": platform }, { fetch });
  const storage = load("session-persistence.native", { expo: { requireNativeModule: () => disk } });
  const session = load("session", {
    "./api": api, "./session-persistence": storage, "react-native": platform,
    "expo-modules-core": { uuid: { v4: randomUUID } },
  });
  return { api, session };
}

const json = (value, status = 200) => new Response(JSON.stringify(value), { status });
const issued = (id, seq) => ({
  user: { id }, session_id: id, access_token: "access-" + seq, refresh_token: "refresh-" + seq,
});

test("a fresh native JS process restores from secure storage and distinguishes offline from missing keys", async () => {
  const disk = nativeDisk();
  await client(disk, async () => json(issued("A", 1))).session.login("a", "pw");
  assert.ok(!disk.value.includes("access-1"));
  const offline = client(disk, async () => { throw new TypeError("offline"); });
  await offline.session.restore();
  assert.equal(offline.session.snapshot().status, "unavailable");
  const attempt = JSON.parse(disk.value).attempt;
  const cold = client(disk, async (url, init) => {
    assert.ok(url.endsWith("/auth/refresh"));
    assert.equal(JSON.parse(init.body).attempt, attempt);
    assert.equal(init.headers.Authorization, "Bearer refresh-1");
    return json(issued("A", 2));
  });
  await cold.session.restore();
  assert.equal(cold.session.snapshot().user.id, "A");
  assert.equal(JSON.parse(disk.value).refresh, "refresh-2");
  disk.getValueWithKeyAsync = async () => { throw new Error("Cannot decrypt"); };
  await client(disk, () => assert.fail("no credential")).session.restore();
  assert.equal(disk.value, null);
  const missing = client(nativeDisk(), () => assert.fail("no credential"));
  await missing.session.restore();
  assert.equal(missing.session.snapshot().status, "signedOut");
});

test("parallel and late 401s share a rotation, and each protected call retries once", async () => {
  let renewals = 0;
  const disk = nativeDisk();
  const seen = new Map();
  const { session, api } = client(disk, async (url, init) => {
    if (url.endsWith("/auth/login")) return json(issued("A", 1));
    if (url.endsWith("/auth/refresh")) { renewals++; return json(issued("A", 2)); }
    seen.set(url, (seen.get(url) ?? 0) + 1);
    if (init.headers.Authorization === "Bearer access-1") {
      if (url.endsWith("/late")) await new Promise(resolve => setTimeout(resolve, 20));
      return json({}, 401);
    }
    return json(["A"]);
  });
  await session.login("a", "pw");
  const paths = ["/courses", "/documents", "/notes", "/late"];
  const results = await Promise.all(paths.map(p => api.request(p, "A")));
  assert.equal(renewals, 1);
  assert.ok(results.every(r => r[0] === "A"));
  assert.deepEqual([...seen.values()], [2, 2, 2, 2]);
});

test("a failed refresh can be retried after reconnection, and a rejected refresh ends the session", async () => {
  let network = false;
  const disk = nativeDisk();
  const { session, api } = client(disk, async (url) => {
    if (url.endsWith("/auth/login")) return json(issued("A", 1));
    if (url.endsWith("/auth/refresh") && !network) throw new TypeError("offline");
    return json({}, 401);
  });
  await session.login("a", "pw");
  await assert.rejects(api.request("/notes", "A"));
  assert.equal(session.snapshot().status, "authenticated");
  assert.ok(disk.value.includes("refresh-1"));
  network = true;
  await assert.rejects(api.request("/notes", "A"));
  assert.equal(session.snapshot().status, "signedOut");
  assert.equal(disk.value, null);
});

test("offline logout locks the UI and a cold start completes server logout before any restore", async () => {
  const disk = nativeDisk();
  const first = client(disk, async url => {
    if (url.endsWith("/auth/login")) return json(issued("A", 1));
    throw new TypeError("offline");
  });
  await first.session.login("a", "pw");
  await first.session.logout();
  assert.equal(first.session.snapshot().status, "unavailable");
  assert.equal(JSON.parse(disk.value).loggingOut, true);
  const cold = client(disk, async (url, init) => {
    assert.ok(url.endsWith("/auth/logout"));
    assert.equal(init.headers.Authorization, "Bearer refresh-1");
    return new Response(null, { status: 204 });
  });
  await cold.session.restore();
  assert.equal(cold.session.snapshot().status, "signedOut");
  assert.equal(disk.value, null);
});

test("delayed responses from A never reach B or retry using B's identity", async () => {
  const disk = nativeDisk();
  let complete;
  const { session, api } = client(disk, async (url, init) => {
    if (url.endsWith("/auth/login")) {
      const id = JSON.parse(init.body).email;
      return json(issued(id, id));
    }
    if (url.endsWith("/notes")) return new Promise(resolve => { complete = resolve; });
    throw new Error("Unexpected request");
  });
  await session.login("A", "pw");
  const old = api.request("/notes", "A");
  await session.login("B", "pw");
  complete(json(["private A"]));
  await assert.rejects(old, error => error.status === 401);
  await assert.rejects(api.request("/courses", "A"));
  assert.equal(session.snapshot().user.id, "B");
});

test("a second protected 401 stops after one retry and signs out", async () => {
  let renewals = 0, calls = 0;
  const disk = nativeDisk();
  const { session, api } = client(disk, async (url) => {
    if (url.endsWith("/auth/login")) return json(issued("A", 1));
    if (url.endsWith("/auth/refresh")) { renewals++; return json(issued("A", 2)); }
    if (url.endsWith("/auth/logout")) return new Response(null, { status: 204 });
    calls++;
    return json({}, 401);
  });
  await session.login("a", "pw");
  await assert.rejects(api.request("/courses", "A"));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(renewals, 1);
  assert.equal(calls, 2);
  assert.equal(session.snapshot().status, "signedOut");
});

test("logout still calls the server when local session metadata was lost", async () => {
  const disk = nativeDisk();
  let revoked = false;
  const { session } = client(disk, async (url, init) => {
    if (url.endsWith("/auth/login")) return json(issued("A", 1));
    assert.ok(url.endsWith("/auth/logout"));
    assert.equal(init.headers.Authorization, "Bearer access-1");
    assert.equal(JSON.parse(init.body).session_id, "A");
    revoked = true;
    return new Response(null, { status: 204 });
  });
  await session.login("a", "pw");
  disk.value = null;
  await session.logout();
  assert.ok(revoked);
  assert.equal(session.snapshot().status, "signedOut");
});
