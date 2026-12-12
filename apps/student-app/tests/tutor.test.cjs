const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/tutor.ts");
const { outputText } = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

function loadTutor(request = async () => ({})) {
  const context = {
    exports: {}, AbortController, setTimeout, clearTimeout,
    require: (name) => {
      assert.equal(name, "./api");
      return { ApiError, request };
    },
  };
  vm.runInNewContext(outputText, context, { filename: sourcePath });
  return context.exports;
}

const tutor = loadTutor();
const none = { kind: "none" };

const plain = (value) => JSON.parse(JSON.stringify(value));

test("builds the backend request body for each mode", () => {
  assert.deepEqual(plain(tutor.buildTutorRequest({ mode: "explain", question: "  Phân số là gì? ", source: none }).body),
    { mode: "explain", question: "Phân số là gì?" });
  assert.deepEqual(plain(tutor.buildTutorRequest({ mode: "correct", question: "Giải 3x + 6 = 21", attempt: " 3x = 27 ", source: none }).body),
    { mode: "correct", question: "Giải 3x + 6 = 21", student_attempt: "3x = 27" });
  assert.deepEqual(plain(tutor.buildTutorRequest({ mode: "explain", question: "Điểm giữa kỳ?", source: { kind: "notes", courseId: "c1" } }).body),
    { mode: "explain", question: "Điểm giữa kỳ?", grounded: true, course_id: "c1" });
  assert.deepEqual(plain(tutor.buildTutorRequest({ mode: "hint", question: "Gợi ý", source: { kind: "documents", documentIds: ["d1", "d1", "d2"] } }).body),
    { mode: "hint", question: "Gợi ý", grounded: true, document_ids: ["d1", "d2"] });
  assert.deepEqual(plain(tutor.buildTutorRequest({ mode: "practice", question: "Chu vi?", source: none, courseId: "c9" }).body),
    { mode: "practice", question: "Chu vi?", course_id: "c9" });
});

test("rejects invalid input before calling the server", () => {
  const errors = [
    { mode: "explain", question: "   ", source: none },
    { mode: "correct", question: "Đề", attempt: " ", source: none },
    { mode: "explain", question: "x".repeat(2001), source: none },
    { mode: "explain", question: "Đề", source: { kind: "documents", documentIds: [] } },
    { mode: "explain", question: "Đề", source: { kind: "documents", documentIds: ["1", "2", "3", "4", "5"] } },
    { mode: "practice", question: "Đề", source: { kind: "notes" } },
  ];
  for (const input of errors) assert.ok(tutor.buildTutorRequest(input).error, JSON.stringify(input).slice(0, 80));
});

test("PDF, DOCX, and PPTX documents can ground answers", () => {
  assert.equal(tutor.isGroundableDocument({ original_name: "Bai giang.DOCX" }), true);
  assert.equal(tutor.isGroundableDocument({ original_name: "slide.pptx " }), true);
  assert.equal(tutor.isGroundableDocument({ original_name: "giao-trinh.pdf" }), true);
  assert.equal(tutor.isGroundableDocument({ original_name: "anh.png" }), false);
});

test("describes every reply status in plain Vietnamese", () => {
  const base = { mode: "explain", answer: "Đáp số: 5.", model: "final", citations: [], practice: null };
  assert.deepEqual({ ...tutor.describeReply({ ...base, status: "answered" }) },
    { tone: "answer", title: "Gia sư trả lời", body: "Đáp số: 5.", modelLabel: "Gia sư đã huấn luyện" });
  assert.equal(tutor.describeReply({ ...base, status: "insufficient_evidence", model: null }).tone, "warning");
  assert.equal(tutor.describeReply({ ...base, status: "needs_verification", mode: "practice" }).tone, "info");
  assert.equal(tutor.describeReply({ ...base, status: "answered", model: "base" }).modelLabel, "Model gốc");
  const citedOnly = tutor.describeReply({ ...base, answer: "q", status: "answered", citations: [{ quote: "q" }] });
  assert.equal(citedOnly.title, "Trích dẫn từ học liệu của bạn");
  assert.equal(citedOnly.body, "");
  const citedSynthesized = tutor.describeReply({ ...base, status: "answered", citations: [{ quote: "q" }] });
  assert.equal(citedSynthesized.title, "Gia sư trả lời theo học liệu");
  assert.equal(citedSynthesized.body, "Đáp số: 5.");
});

test("maps errors to friendly messages", () => {
  assert.match(tutor.tutorErrorMessage(new ApiError(503, "x")), /server model/);
  assert.match(tutor.tutorErrorMessage(new ApiError(404, "x")), /chưa được bật/);
  assert.match(tutor.tutorErrorMessage(new ApiError(401, "x")), /đăng nhập/);
  const aborted = new Error("x"); aborted.name = "AbortError";
  assert.equal(tutor.tutorErrorMessage(aborted), "Đã hủy câu hỏi.");
});

test("converts a generated practice question for saving", () => {
  const practice = { prompt: "Chu vi?", options: ["12 cm", "24 cm"], correct_option_index: 1, explanation: "2 × 12" };
  const input = tutor.practiceToQuestionInput(practice);
  assert.deepEqual({ ...input, options: [...input.options] }, practice);
  assert.notEqual(input.options, practice.options);
});

test("grades interactive generated quiz selections accurately", () => {
  const questions = [
    { prompt: "Q1", options: ["A", "B", "C", "D"], correct_option_index: 0, explanation: "E1" },
    { prompt: "Q2", options: ["A", "B", "C", "D"], correct_option_index: 2, explanation: "E2" },
    { prompt: "Q3", options: ["A", "B", "C", "D"], correct_option_index: 1, explanation: "E3" },
  ];
  assert.deepEqual(
    { ...tutor.gradeGeneratedQuiz(questions, { 0: 0, 1: 3 }) },
    { total: 3, answered: 2, correct: 1, wrong: 1, unanswered: 1, percent: 33 },
  );
  assert.deepEqual(
    { ...tutor.gradeGeneratedQuiz(questions, { 0: 0, 1: 2, 2: 1 }) },
    { total: 3, answered: 3, correct: 3, wrong: 0, unanswered: 0, percent: 100 },
  );
});

test("answer posts JSON to the tutor endpoint and status reads health", async () => {
  const calls = [];
  const api = loadTutor(async (endpoint, token, init) => {
    calls.push({ endpoint, token, init });
    return endpoint === "/health" ? { status: "ok", ai_enabled: true } : { status: "answered" };
  });
  assert.equal(await api.tutorApi.status(), true);
  await api.tutorApi.answer("session-1", { mode: "explain", question: "Q" });
  const posted = calls[1];
  assert.equal(posted.endpoint, "/tutor/answer");
  assert.equal(posted.token, "session-1");
  assert.equal(posted.init.method, "POST");
  assert.deepEqual(JSON.parse(posted.init.body), { mode: "explain", question: "Q" });
  assert.equal(calls[0].token, null);
});

test("answer times out with a TimeoutError and supports cancellation", async () => {
  const hanging = loadTutor((_endpoint, _token, init) => new Promise((_, reject) => {
    init.signal.addEventListener("abort", () => { const error = new Error("aborted"); error.name = "AbortError"; reject(error); });
  }));
  await assert.rejects(hanging.tutorApi.answer("s", { mode: "explain", question: "Q" }, undefined, 20), { name: "TimeoutError" });
  const controller = new AbortController();
  const pending = hanging.tutorApi.answer("s", { mode: "explain", question: "Q" }, controller.signal, 10_000);
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
});
