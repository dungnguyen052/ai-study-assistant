const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/practice.ts");
const { outputText } = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

function loadPractice(request) {
  const context = {
    exports: {}, URLSearchParams,
    require: (name) => {
      assert.equal(name, "./api");
      return { request };
    },
  };
  vm.runInNewContext(outputText, context, { filename: sourcePath });
  return context.exports;
}

const authored = { prompt: "  Hai cộng hai bằng mấy? ", options: [" 3 ", "4", "5"], correct_option_index: 1, explanation: "  2 + 2 = 4 " };
const questions = [
  { id: "q1", options: [{ id: "a1" }, { id: "b1" }] },
  { id: "q2", options: [{ id: "a2" }, { id: "b2" }] },
  { id: "q3", options: [{ id: "a3" }, { id: "b3" }] },
];
const newRun = () => ({ index: 0, selections: {}, submission: null });

test("question editing validates empty, duplicate, escaped-Unicode and missing answer choices", () => {
  const { validateQuestionInput } = loadPractice();
  assert.equal(validateQuestionInput(authored), null);
  assert.match(validateQuestionInput({ ...authored, prompt: " " }), /nội dung/);
  assert.match(validateQuestionInput({ ...authored, options: ["4"] }), /2 đến 6/);
  assert.match(validateQuestionInput({ ...authored, options: ["4", " "] }), /đầy đủ/);
  assert.match(validateQuestionInput({ ...authored, options: [" É ", "e\u0301"] }), /trùng/);
  for (const correct_option_index of [-1, 3, 1.5]) {
    assert.match(validateQuestionInput({ ...authored, correct_option_index }), /đáp án đúng/);
  }
});

test("question navigation keeps answers and ignores choices from a different snapshot question", () => {
  const { updatePracticeRun, buildPracticeAnswers } = loadPractice();
  let run = updatePracticeRun(newRun(), { type: "select", optionId: "b1" }, questions);
  run = updatePracticeRun(run, { type: "go", index: 100 }, questions);
  assert.equal(run.index, 2);
  const invalid = updatePracticeRun(run, { type: "select", optionId: "b1" }, questions);
  assert.equal(invalid, run);
  run = updatePracticeRun(run, { type: "select", optionId: "a3" }, questions);
  run = updatePracticeRun(run, { type: "go", index: -5 }, questions);
  assert.equal(run.index, 0);
  assert.equal(run.selections.q1, "b1");
  assert.deepEqual(Array.from(buildPracticeAnswers(questions, run.selections), (answer) => ({ ...answer })), [
    { question_id: "q1", option_id: "b1" },
    { question_id: "q2", option_id: null },
    { question_id: "q3", option_id: "a3" },
  ]);
});

test("an attempted submission freezes the same selections for a retry", () => {
  const { updatePracticeRun, buildPracticeAnswers } = loadPractice();
  const initial = updatePracticeRun(newRun(), { type: "select", optionId: "b1" }, questions);
  const answers = buildPracticeAnswers(questions, initial.selections);
  const locked = updatePracticeRun(initial, { type: "submit", answers }, questions);
  const otherQuestion = updatePracticeRun(locked, { type: "go", index: 1 }, questions);
  assert.equal(otherQuestion.submission, answers);
  assert.equal(updatePracticeRun(otherQuestion, { type: "select", optionId: "a2" }, questions), otherQuestion);
  assert.equal(updatePracticeRun(locked, { type: "submit", answers: [] }, questions), locked);
  assert.equal(newRun().submission, null);
});

test("requests use authenticated scopes and the submit body contains only answers", async () => {
  const calls = [];
  const { practiceApi } = loadPractice(async (...args) => { calls.push(args); });
  const signal = new AbortController().signal;
  await practiceApi.listQuizzes("identity-a", { courseId: "course/1", limit: 10, offset: 20 }, signal);
  await practiceApi.createQuestion("set/1", authored, "identity-a");
  await practiceApi.start("set/1", "identity-b", signal);
  await practiceApi.submit("attempt/1", [{ question_id: "q1", option_id: null }], "identity-b", signal);

  assert.deepEqual(calls.map(([endpoint, identity]) => [endpoint, identity]), [
    ["/practice/quizzes?course_id=course%2F1&limit=10&offset=20", "identity-a"],
    ["/practice/quizzes/set%2F1/questions", "identity-a"],
    ["/practice/quizzes/set%2F1/attempts", "identity-b"],
    ["/practice/attempts/attempt%2F1/submit", "identity-b"],
  ]);
  assert.equal(calls[0][2].signal, signal);
  assert.deepEqual(JSON.parse(calls[1][2].body), { prompt: "Hai cộng hai bằng mấy?", options: ["3", "4", "5"], correct_option_index: 1, explanation: "2 + 2 = 4" });
  assert.equal(calls[2][2].method, "POST");
  assert.equal(calls[2][2].body, undefined);
  assert.equal(calls[3][2].signal, signal);
  assert.deepEqual(JSON.parse(calls[3][2].body), { answers: [{ question_id: "q1", option_id: null }] });
});

test("snapshot review and progress reuse the session and submit no client result data", async () => {
  const calls = [];
  const { practiceApi } = loadPractice(async (...args) => { calls.push(args); });
  const signal = new AbortController().signal;
  await practiceApi.review("old/attempt", "identity-a", signal);
  await practiceApi.getProgress("identity-a", { recentLimit: 5, courseLimit: 10, courseOffset: 20 }, signal);
  assert.equal(calls[0][0], "/practice/attempts/old%2Fattempt/review");
  assert.equal(calls[0][1], "identity-a");
  assert.equal(calls[0][2].method, "POST");
  assert.equal(calls[0][2].body, undefined);
  assert.equal(calls[0][2].signal, signal);
  assert.equal(calls[1][0], "/progress?recent_limit=5&course_limit=10&course_offset=20");
  assert.equal(calls[1][1], "identity-a");
  assert.equal(calls[1][2].signal, signal);
});
