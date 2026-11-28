const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

function compileModule(name) {
  const sourcePath = path.join(__dirname, "../src/lib", `${name}.ts`);
  const { outputText } = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  return new vm.Script(outputText, { filename: sourcePath });
}

const learningModule = compileModule("learning");
const loadModule = compileModule("load");

function loadLearning(request) {
  const timeoutContext = { exports: {}, AbortController, setTimeout, clearTimeout };
  loadModule.runInNewContext(timeoutContext);
  const context = {
    exports: {},
    require: (name) => {
      if (name === "./load") return timeoutContext.exports;
      assert.equal(name, "./api");
      return { request };
    },
  };
  learningModule.runInNewContext(context);
  return context.exports;
}

test("the Dashboard waits for rapid content opens in order even when one write fails", async () => {
  const first = Promise.withResolvers();
  const started = Promise.withResolvers();
  const calls = [];
  const { recordLearningOpen, getLastOpened } = loadLearning(async (endpoint, account, init) => {
    assert.equal(endpoint, "/learning/last-opened");
    assert.equal(account, "account-a");
    if (init.method !== "PUT") {
      calls.push("list");
      return calls[1];
    }
    const body = JSON.parse(init.body);
    calls.push(body);
    if (body.kind === "note") {
      started.resolve();
      await first.promise;
    }
  });

  const failedOpen = assert.rejects(recordLearningOpen("note", "note-id", "account-a"), /offline/);
  const nextOpen = recordLearningOpen("document", "file-id", "account-a");
  const dashboard = getLastOpened("account-a");
  await started.promise;
  assert.deepEqual(calls, [{ kind: "note", content_id: "note-id" }]);

  first.reject(new Error("offline"));
  await Promise.all([failedOpen, nextOpen]);
  assert.deepEqual(await dashboard, { kind: "document", content_id: "file-id" });
  assert.equal(calls[2], "list");
});

test("a pending open stays account-scoped and skips an aborted Dashboard request", async () => {
  const first = Promise.withResolvers();
  const accountsRead = [];
  const { recordLearningOpen, getLastOpened } = loadLearning(async (_endpoint, account, init) => {
    if (init.method === "PUT") return first.promise;
    accountsRead.push(account);
    return null;
  });

  const write = recordLearningOpen("note", "note-id", "account-a");
  const controller = new AbortController();
  const readA = getLastOpened("account-a", controller.signal);
  controller.abort();
  assert.equal(await getLastOpened("account-b"), null);
  first.resolve();
  await Promise.all([write, readA]);
  assert.deepEqual(accountsRead, ["account-b"]);
});

test("a timed-out load aborts the underlying request and reports an error to the active screen", async () => {
  let deadline;
  let requestSignal;
  const caller = new AbortController();
  const context = {
    exports: {}, AbortController,
    setTimeout(callback, delay) {
      assert.equal(delay, 15_000);
      deadline = callback;
    },
    clearTimeout() {},
  };
  loadModule.runInNewContext(context);
  const pending = context.exports.loadWithTimeout((signal) => {
    requestSignal = signal;
    return new Promise(() => {});
  }, caller.signal);

  deadline();
  await assert.rejects(pending, /Máy chủ phản hồi quá lâu/);
  assert.equal(requestSignal.aborted, true);
  assert.equal(caller.signal.aborted, false);
});
