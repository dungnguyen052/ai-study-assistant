const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/ai.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

class ApiError extends Error {
  constructor(status, message = "Server error") { super(message); this.status = status; }
}

function loadAi(request = async () => undefined) {
  const context = {
    exports: {}, Error,
    require(name) {
      assert.equal(name, "./api");
      return { ApiError, request };
    },
  };
  vm.runInNewContext(compiled, context, { filename: sourcePath });
  return context.exports;
}

test("AI client encodes ids, scopes conversations and sends explicit modes", async () => {
  const calls = [];
  const { aiApi } = loadAi(async (...args) => { calls.push(args); return { ok: true }; });
  await aiApi.create({ title: "Study", document_id: "doc-1" }, "token");
  await aiApi.get("chat /?#+%", "token");
  await aiApi.send("chat-1", "  Explain this  ", "explain", "token");
  await aiApi.summarize("doc /?#+%", "token");
  assert.equal(calls[0][0], "/conversations");
  assert.deepEqual(JSON.parse(calls[0][2].body), { title: "Study", document_id: "doc-1" });
  assert.equal(calls[1][0], "/conversations/chat%20%2F%3F%23%2B%25");
  assert.deepEqual(JSON.parse(calls[2][2].body), { content: "Explain this", mode: "explain" });
  assert.equal(calls[3][0], "/documents/doc%20%2F%3F%23%2B%25/summary");
});

test("AI errors expose safe quota and availability messages", () => {
  const { aiErrorMessage } = loadAi();
  assert.match(aiErrorMessage(new ApiError(429)), /quota/);
  assert.match(aiErrorMessage(new ApiError(503)), /không khả dụng/);
  assert.match(aiErrorMessage(new ApiError(404)), /quyền truy cập/);
});

test("scope labels use local course and document metadata", () => {
  const { scopeLabel } = loadAi();
  const courses = [{ id: "course-1", title: "Toán" }];
  const documents = [{ id: "doc-1", original_name: "Đại số.pdf" }];
  assert.equal(scopeLabel({ document_id: "doc-1", course_id: null }, courses, documents), "Đại số.pdf");
  assert.equal(scopeLabel({ document_id: null, course_id: "course-1" }, courses, documents), "Toán");
  assert.equal(scopeLabel({ document_id: null, course_id: null }, courses, documents), "Tất cả tài liệu");
});
