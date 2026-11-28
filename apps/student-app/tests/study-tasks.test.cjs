const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/study-tasks.ts");
const { outputText } = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function loadTasks(request) {
  const context = {
    exports: {}, Date, URLSearchParams,
    require: (name) => {
      assert.equal(name, "./api");
      return { request };
    },
  };
  vm.runInNewContext(outputText, context, { filename: sourcePath });
  return context.exports;
}

test("date-only input validates the calendar and round-trips without timezone conversion", () => {
  const { parseStudyTaskDate, formatStudyTaskDate } = loadTasks();
  assert.equal(parseStudyTaskDate(" 1/2/2028 "), "2028-02-01");
  assert.equal(parseStudyTaskDate("29/02/2028"), "2028-02-29");
  assert.equal(parseStudyTaskDate("29/02/2000"), "2000-02-29");
  assert.equal(formatStudyTaskDate("2028-02-29"), "29/02/2028");
  assert.equal(parseStudyTaskDate(" "), null);
  assert.equal(formatStudyTaskDate(null), "");
  for (const invalid of ["29/02/2026", "29/02/1900", "31/04/2026", "00/04/2026", "01/01/0000", "2026-04-01"]) {
    assert.equal(parseStudyTaskDate(invalid), undefined, invalid);
  }
});

test("today follows the device calendar when local midnight differs from UTC", () => {
  const { getLocalDateKey } = loadTasks();
  const previous = process.env.TZ;
  try {
    process.env.TZ = "Asia/Ho_Chi_Minh";
    assert.equal(getLocalDateKey(new Date("2026-11-24T16:59:00Z")), "2026-11-24");
    assert.equal(getLocalDateKey(new Date("2026-11-24T17:00:00Z")), "2026-11-25");
  } finally {
    if (previous === undefined) delete process.env.TZ;
    else process.env.TZ = previous;
  }
});

test("unfinished tasks use ordered calendar groups and nearest upcoming deadlines first", () => {
  const { groupStudyTasks } = loadTasks();
  const tasks = [
    { id: "undated", deadline: null, completed: false },
    { id: "far", deadline: "2027-01-02", completed: false },
    { id: "today", deadline: "2026-11-25", completed: false },
    { id: "overdue", deadline: "2026-10-28", completed: false },
    { id: "completed", deadline: "2026-10-27", completed: true },
    { id: "soon", deadline: "2026-11-27", completed: false },
  ];
  const groups = groupStudyTasks(tasks, "2026-11-25");
  assert.deepEqual(Object.keys(groups), ["overdue", "today", "upcoming", "undated"]);
  const ids = (group) => Array.from(group, (task) => task.id);
  assert.deepEqual(ids(groups.overdue), ["overdue"]);
  assert.deepEqual(ids(groups.today), ["today"]);
  assert.deepEqual(ids(groups.upcoming), ["soon", "far"]);
  assert.deepEqual(ids(groups.undated), ["undated"]);
});

test("only a task name is required and name length counts Unicode code points", () => {
  const { validateStudyTaskInput } = loadTasks();
  const input = { title: " Đọc chương 4 ", course_id: null, deadline: null };
  assert.equal(validateStudyTaskInput(input), null);
  assert.match(validateStudyTaskInput({ ...input, title: " " }), /nhập tên/);
  assert.equal(validateStudyTaskInput({ ...input, title: "📚".repeat(160) }), null);
  assert.match(validateStudyTaskInput({ ...input, title: "📚".repeat(161) }), /160/);
  assert.match(validateStudyTaskInput({ ...input, deadline: "2026-02-29" }), /ngày hợp lệ/);
});

test("task requests preserve session and scope, encode IDs and send only editable fields", async () => {
  const calls = [];
  const { studyTaskApi } = loadTasks(async (...args) => { calls.push(args); });
  const signal = new AbortController().signal;
  await studyTaskApi.list("account-a", { completed: false, limit: 5, offset: 10, courseId: "a/b", today: "2026-11-25" }, signal);
  await studyTaskApi.create({ title: " Viết bài ", course_id: null, deadline: null, owner_id: "account-b" }, "account-a");
  await studyTaskApi.update("a/b", { completed: false, course_id: null, deadline: null }, "account-a");
  await studyTaskApi.remove("a/b", "account-a");

  assert.deepEqual(Array.from(calls[0]).slice(0, 2), ["/study-tasks?completed=false&limit=5&offset=10&course_id=a%2Fb&today=2026-11-25", "account-a"]);
  assert.equal(calls[0][2].signal, signal);
  assert.equal(calls[1][2].method, "POST");
  assert.deepEqual(JSON.parse(calls[1][2].body), { title: "Viết bài", course_id: null, deadline: null });
  assert.equal(calls[2][0], "/study-tasks/a%2Fb");
  assert.equal(calls[2][2].method, "PATCH");
  assert.deepEqual(JSON.parse(calls[2][2].body), { completed: false, course_id: null, deadline: null });
  assert.equal(calls[3][2].method, "DELETE");
});
