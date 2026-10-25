const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/courses.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

class ApiError extends Error {
  constructor(status, message = "Server error") {
    super(message);
    this.status = status;
  }
}

function loadCourses(request = async () => undefined) {
  const context = {
    exports: {},
    require: (name) => {
      assert.equal(name, "./api");
      return { ApiError, request };
    },
    Error,
  };
  vm.runInNewContext(compiled, context, { filename: sourcePath });
  return context.exports;
}

const validInput = { title: "Giải thuật", subject: "CNTT", description: "Cấu trúc dữ liệu" };

test("normalization trims fields, defaults the subject and preserves the original input", () => {
  const { normalizeCourseInput } = loadCourses();
  const input = { title: " \nGiải thuật\t ", subject: " \t ", description: " \nMô tả\n " };
  const original = { ...input };
  assert.deepEqual({ ...normalizeCourseInput(input) }, {
    title: "Giải thuật", subject: "Cá nhân", description: "Mô tả",
  });
  assert.deepEqual(input, original);
  assert.deepEqual({ ...normalizeCourseInput({ ...validInput, subject: "  Khoa học  ", description: " \n " }) }, {
    title: "Giải thuật", subject: "Khoa học", description: "",
  });
});

test("title is required after whitespace normalization", () => {
  const { validateCourseInput } = loadCourses();
  for (const title of ["", " ", "\n\t\r", "\u00a0\u3000"]) {
    assert.match(validateCourseInput({ ...validInput, title }), /nhập tên môn học/);
  }
});

for (const [field, limit, errorPattern] of [
  ["title", 120, /Tên môn học/],
  ["subject", 120, /Lĩnh vực/],
  ["description", 2000, /Mô tả/],
]) {
  test(`${field} accepts its boundary and rejects one character above it`, () => {
    const { validateCourseInput } = loadCourses();
    assert.equal(validateCourseInput({ ...validInput, [field]: "a".repeat(limit) }), null);
    assert.match(validateCourseInput({ ...validInput, [field]: "a".repeat(limit + 1) }), errorPattern);
    assert.equal(validateCourseInput({ ...validInput, [field]: `  ${"a".repeat(limit)}\n` }), null);
  });

  test(`${field} counts Unicode code points consistently with backend validation`, () => {
    const { validateCourseInput } = loadCourses();
    assert.equal(validateCourseInput({ ...validInput, [field]: "📚".repeat(limit) }), null);
    assert.match(validateCourseInput({ ...validInput, [field]: "📚".repeat(limit + 1) }), errorPattern);
  });
}

test("optional empty subject and description remain valid", () => {
  const { validateCourseInput } = loadCourses();
  assert.equal(validateCourseInput({ title: "Toán", subject: "", description: "" }), null);
  assert.equal(validateCourseInput({ title: " Toán ", subject: "\t", description: "\n" }), null);
});

test("list and detail pass authentication and cancellation signals to the existing API", async () => {
  const calls = [];
  const result = [{ id: "course-1", ...validInput }];
  const { courseApi } = loadCourses(async (...args) => {
    calls.push(args);
    return result;
  });
  const controller = new AbortController();
  assert.equal(await courseApi.list("my-token", controller.signal), result);
  assert.equal(await courseApi.get("môn /?#+%", "my-token", controller.signal), result);
  assert.equal(calls[0][0], "/courses");
  assert.equal(calls[1][0], `/courses/${encodeURIComponent("môn /?#+%")}`);
  for (const [, token, options] of calls) {
    assert.equal(token, "my-token");
    assert.equal(options.signal, controller.signal);
    assert.equal(options.method, undefined);
    assert.equal(options.body, undefined);
  }
});

test("create and update send normalized JSON using POST and PATCH and return the server course", async () => {
  const calls = [];
  const saved = { id: "course-1", ...validInput };
  const { courseApi } = loadCourses(async (...args) => {
    calls.push(args);
    return saved;
  });
  const input = { title: " Toán ", subject: " ", description: " Mô tả " };
  assert.equal(await courseApi.create(input, "my-token"), saved);
  assert.equal(await courseApi.update("course/1?", input, "my-token"), saved);
  assert.equal(calls[0][0], "/courses");
  assert.equal(calls[0][2].method, "POST");
  assert.equal(calls[1][0], "/courses/course%2F1%3F");
  assert.equal(calls[1][2].method, "PATCH");
  for (const [, token, options] of calls) {
    assert.equal(token, "my-token");
    assert.deepEqual(JSON.parse(options.body), { title: "Toán", subject: "Cá nhân", description: "Mô tả" });
  }
});

test("delete uses the encoded course path and DELETE with no request body", async () => {
  let captured;
  const { courseApi } = loadCourses(async (...args) => { captured = args; });
  assert.equal(await courseApi.remove("course/1%", "my-token"), undefined);
  assert.equal(captured[0], "/courses/course%2F1%25");
  assert.equal(captured[1], "my-token");
  assert.equal(captured[2].method, "DELETE");
  assert.equal(captured[2].body, undefined);
});

for (const status of [401, 403, 404, 422, 500]) {
  test(`failed mutations preserve the original HTTP ${status} error`, async () => {
    const failure = new ApiError(status, `Error ${status}`);
    const { courseApi } = loadCourses(async () => { throw failure; });
    for (const mutation of [
      () => courseApi.create(validInput, "my-token"),
      () => courseApi.update("course-1", validInput, "my-token"),
      () => courseApi.remove("course-1", "my-token"),
    ]) {
      await assert.rejects(mutation(), (error) => error === failure);
    }
  });
}

test("failed reads and aborted requests reject without replacing the original error", async () => {
  for (const failure of [new Error("Network unavailable"), new DOMException("Aborted", "AbortError")]) {
    const { courseApi } = loadCourses(async () => { throw failure; });
    await assert.rejects(courseApi.list("my-token"), (error) => error === failure);
    await assert.rejects(courseApi.get("course-1", "my-token"), (error) => error === failure);
  }
});

test("course errors explain authentication, authorization and missing courses", () => {
  const { courseErrorMessage } = loadCourses();
  assert.match(courseErrorMessage(new ApiError(401)), /đăng nhập lại/);
  assert.match(courseErrorMessage(new ApiError(403)), /không có quyền thực hiện/);
  assert.match(courseErrorMessage(new ApiError(404)), /không tồn tại hoặc bạn không có quyền/);
  assert.equal(courseErrorMessage(new ApiError(422, "Invalid description")), "Invalid description");
  assert.equal(courseErrorMessage(new Error("Network unavailable")), "Network unavailable");
  for (const unknown of [null, undefined, {}, "Unknown failure"]) {
    assert.match(courseErrorMessage(unknown), /Vui lòng thử lại/);
  }
});
