const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/learning.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

function loadLearning(request) {
  const context = { exports: {}, require(name) { assert.equal(name, "./api"); return { request }; } };
  vm.runInNewContext(compiled, context, { filename: sourcePath });
  return context.exports;
}

test("quiz client encodes ids and submits answers to backend grading", async () => {
  const calls = [];
  const { quizApi } = loadLearning(async (...args) => { calls.push(args); return {}; });
  await quizApi.get("quiz /?", "token");
  await quizApi.submit("quiz-1", [{ question_id: "q1", choice_id: "c1" }], "token");
  assert.equal(calls[0][0], "/quizzes/quiz%20%2F%3F");
  assert.equal(calls[1][0], "/quizzes/quiz-1/attempts");
  assert.deepEqual(JSON.parse(calls[1][2].body), { answers: [{ question_id: "q1", choice_id: "c1" }] });
});

test("flashcard state and progress use authenticated server endpoints", async () => {
  const calls = [];
  const { flashcardApi, learningApi } = loadLearning(async (...args) => { calls.push(args); return {}; });
  await flashcardApi.setState("deck /", "card ?", true, "token");
  await learningApi.progress("token");
  assert.equal(calls[0][0], "/flashcard-decks/deck%20%2F/cards/card%20%3F/state");
  assert.deepEqual(JSON.parse(calls[0][2].body), { remembered: true });
  assert.equal(calls[1][0], "/learning/progress");
});

test("Tutor resets private state and invalidates old async sessions", () => {
  const tutor = fs.readFileSync(path.join(__dirname, "../app/tutor.tsx"), "utf8");
  assert.match(tutor, /sessionVersion\.current\+\+/);
  assert.match(tutor, /setActive\(null\)/);
  assert.match(tutor, /setSummary\(null\)/);
  assert.match(tutor, /controller\.abort\(\)/);
});
