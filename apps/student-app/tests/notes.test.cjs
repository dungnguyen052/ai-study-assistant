const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/notes.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

class ApiError extends Error {
  constructor(status, message = "Server error") {
    super(message);
    this.status = status;
  }
}

function loadNotes(request = async () => undefined) {
  const context = {
    exports: {},
    require(name) {
      assert.equal(name, "./api");
      return { ApiError, request };
    },
    Error,
  };
  vm.runInNewContext(compiled, context, { filename: sourcePath });
  return context.exports;
}

const validInput = { title: "Đại số", content: "Nội dung ghi chú", course_id: "course-1" };

test("normalization trims title and course ID while preserving content and original input", () => {
  const { normalizeNoteInput } = loadNotes();
  const input = {
    title: " \nĐại số\t ",
    content: "\n  dòng 1\n\n\tdòng 2  \n",
    course_id: " course-1 ",
  };
  const original = { ...input };
  assert.deepEqual({ ...normalizeNoteInput(input) }, {
    title: "Đại số", content: input.content, course_id: "course-1",
  });
  assert.deepEqual(input, original);
  for (const course_id of [null, "", " \n\t "]) {
    assert.equal(normalizeNoteInput({ ...validInput, course_id }).course_id, null);
  }
});

test("title is required after whitespace normalization and content may be empty", () => {
  const { validateNoteInput } = loadNotes();
  for (const title of ["", " ", "\n\t\r", "\u00a0\u3000"]) {
    assert.match(validateNoteInput({ ...validInput, title }), /nhập tiêu đề/);
  }
  for (const content of ["", " \n\t "]) {
    assert.equal(validateNoteInput({ ...validInput, content, course_id: null }), null);
  }
});

for (const [field, limit, errorPattern] of [
  ["title", 160, /Tiêu đề/],
  ["content", 100000, /Nội dung/],
]) {
  test(`${field} accepts its boundary and rejects an extra code point`, () => {
    const { validateNoteInput } = loadNotes();
    for (const character of ["a", "📚"]) {
      assert.equal(validateNoteInput({ ...validInput, [field]: character.repeat(limit) }), null);
      assert.match(validateNoteInput({ ...validInput, [field]: character.repeat(limit + 1) }), errorPattern);
    }
  });
}

test("title length excludes trimmed whitespace, while content length includes it", () => {
  const { validateNoteInput } = loadNotes();
  assert.equal(validateNoteInput({ ...validInput, title: `  ${"a".repeat(160)}\n` }), null);
  assert.match(validateNoteInput({ ...validInput, content: `${"a".repeat(100000)}\n` }), /Nội dung/);
});

test("list builds global, course and unassigned filters and passes authentication and cancellation", async () => {
  const calls = [];
  const result = [{ id: "note-1", ...validInput }];
  const { noteApi } = loadNotes(async (...args) => {
    calls.push(args);
    return result;
  });
  const controller = new AbortController();
  for (const filter of [undefined, {}, { unassigned: false }, { courseId: "môn /?#+%" }, { unassigned: true }]) {
    assert.equal(await noteApi.list("private-token", filter, controller.signal), result);
  }
  assert.deepEqual(calls.map(([endpoint]) => endpoint), [
    "/notes", "/notes", "/notes",
    `/notes?course_id=${encodeURIComponent("môn /?#+%")}`,
    "/notes?unassigned=true",
  ]);
  for (const [endpoint, token, options] of calls) {
    assert.ok(!endpoint.includes("private-token"));
    assert.equal(token, "private-token");
    assert.equal(options.signal, controller.signal);
    assert.equal(options.method, undefined);
    assert.equal(options.body, undefined);
  }
});

test("conflicting filters remain explicit so backend validation cannot silently select a different list", async () => {
  const failure = new ApiError(422);
  let captured;
  const { noteApi } = loadNotes(async (...args) => { captured = args; throw failure; });
  await assert.rejects(noteApi.list("token", { courseId: "course-1", unassigned: true }), (error) => error === failure);
  assert.equal(captured[0], "/notes?course_id=course-1&unassigned=true");
});

test("create and update send normalized JSON and return the unchanged server note", async () => {
  const calls = [];
  const saved = { id: "note-1", ...validInput };
  const { noteApi } = loadNotes(async (...args) => {
    calls.push(args);
    return saved;
  });
  const input = { title: " Đại số ", content: "\n  Nội dung\n\n", course_id: " course-1 " };
  const original = { ...input };
  assert.equal(await noteApi.create(input, "private-token"), saved);
  assert.equal(await noteApi.update("ghi chú /?#+%", input, "private-token"), saved);
  assert.equal(calls[0][0], "/notes");
  assert.equal(calls[0][2].method, "POST");
  assert.equal(calls[1][0], `/notes/${encodeURIComponent("ghi chú /?#+%")}`);
  assert.equal(calls[1][2].method, "PATCH");
  for (const [endpoint, token, options] of calls) {
    assert.equal(token, "private-token");
    assert.ok(!endpoint.includes("private-token"));
    assert.deepEqual(JSON.parse(options.body), {
      title: "Đại số", content: input.content, course_id: "course-1",
    });
  }
  assert.deepEqual(input, original);
});

test("create and update explicitly send null for notes without a course", async () => {
  const bodies = [];
  const { noteApi } = loadNotes(async (_endpoint, _token, options) => { bodies.push(JSON.parse(options.body)); });
  await noteApi.create({ ...validInput, course_id: null }, "token");
  await noteApi.update("note-1", { ...validInput, course_id: " \t " }, "token");
  for (const body of bodies) assert.equal(body.course_id, null);
});

test("delete uses the encoded note path and DELETE without a request body", async () => {
  let captured;
  const { noteApi } = loadNotes(async (...args) => { captured = args; });
  assert.equal(await noteApi.remove("note/1?%", "private-token"), undefined);
  assert.equal(captured[0], "/notes/note%2F1%3F%25");
  assert.equal(captured[1], "private-token");
  assert.equal(captured[2].method, "DELETE");
  assert.equal(captured[2].body, undefined);
});

for (const failure of [
  new ApiError(401), new ApiError(403), new ApiError(404), new ApiError(422), new ApiError(500),
  new Error("Connection lost"), new DOMException("Cancelled", "AbortError"),
]) {
  test(`requests preserve ${failure.status || failure.name} failures and the editor input`, async () => {
    const { noteApi } = loadNotes(async () => { throw failure; });
    const input = { title: " Tiêu đề ", content: "\n  Bản nháp chưa lưu\n", course_id: " course-1 " };
    const original = { ...input };
    for (const call of [
      () => noteApi.list("token", { courseId: "course-1" }),
      () => noteApi.create(input, "token"),
      () => noteApi.update("note-1", input, "token"),
      () => noteApi.remove("note-1", "token"),
    ]) await assert.rejects(call(), (error) => error === failure);
    assert.deepEqual(input, original);
  });
}

test("note errors explain authentication, ownership, missing data and invalid input", () => {
  const { noteErrorMessage } = loadNotes();
  for (const [status, pattern] of [
    [401, /đăng nhập lại/], [403, /không có quyền/],
    [404, /Không tìm thấy ghi chú hoặc môn học/], [422, /kiểm tra tiêu đề, nội dung và môn học/],
  ]) assert.match(noteErrorMessage(new ApiError(status)), pattern);
  assert.equal(noteErrorMessage(new Error("Connection lost")), "Connection lost");
  assert.equal(noteErrorMessage(new ApiError(500, "Server unavailable")), "Server unavailable");
  for (const unknown of [null, undefined, {}, "Unknown failure"]) {
    assert.match(noteErrorMessage(unknown), /Vui lòng thử lại/);
  }
});
