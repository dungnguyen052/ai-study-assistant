const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/vision.ts");
const { outputText } = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
});

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

function loadVision(request = async () => ({}), picker = {}) {
  const context = {
    exports: {}, AbortController, setTimeout, clearTimeout, FormData, Blob, File,
    require: (name) => {
      if (name === "./api") return { ApiError, request };
      if (name === "react-native") return { Platform: { OS: "web" } };
      if (name === "expo-image-picker") return picker;
      throw new Error(`unexpected require ${name}`);
    },
  };
  vm.runInNewContext(outputText, context, { filename: sourcePath });
  return context.exports;
}

const vision = loadVision();
const MB = 1024 * 1024;

test("validates image type and size before upload", () => {
  assert.equal(vision.validateImageAsset({ uri: "x", mimeType: "image/jpeg", fileSize: 2 * MB }), null);
  assert.equal(vision.validateImageAsset({ uri: "x", fileName: "de-bai.HEIC" }), null);
  assert.match(vision.validateImageAsset({ uri: "x", mimeType: "image/png", fileSize: 8 * MB }), /7 MB/);
  assert.match(vision.validateImageAsset({ uri: "x", mimeType: "image/gif", fileSize: 10 }), /JPG, PNG/);
  assert.match(vision.validateImageAsset({ uri: "x", fileName: "bai.pdf" }), /JPG, PNG/);
  assert.match(vision.validateImageAsset({ uri: "x", mimeType: "image/png", fileSize: 0 }), /trống/);
});

test("status reads both tutor and vision flags from health", async () => {
  const api = loadVision(async (endpoint, token) => {
    assert.equal(endpoint, "/health");
    assert.equal(token, null);
    return { status: "ok", ai_enabled: false, vision_enabled: true };
  });
  assert.deepEqual({ ...(await api.fetchAiStatus()) }, { tutor: false, vision: true });
});

test("explainImage posts multipart form with mode and trimmed question", async () => {
  const calls = [];
  const api = loadVision(async (endpoint, token, init) => {
    calls.push({ endpoint, token, init });
    return { mode: "explain", answer: "ok", model: "gemini-test", truncated: false };
  });
  const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "photo.jpg", { type: "image/jpeg" });
  const reply = await api.explainImage("session-1", { uri: "blob:1", file, mimeType: "image/jpeg" }, { mode: "explain", question: "  câu 2  " });
  assert.equal(reply.answer, "ok");
  const [{ endpoint, token, init }] = calls;
  assert.equal(endpoint, "/tutor/image");
  assert.equal(token, "session-1");
  assert.equal(init.method, "POST");
  assert.equal(init.body.get("mode"), "explain");
  assert.equal(init.body.get("question"), "câu 2");
  assert.equal(init.body.get("file").name, "photo.jpg");

  await api.explainImage("s", { uri: "blob:1", file, mimeType: "image/jpeg" }, { mode: "transcribe", question: "  " });
  assert.equal(calls[1].init.body.get("question"), null);
  await assert.rejects(api.explainImage("s", { uri: "blob:1", file }, { mode: "explain", question: "x".repeat(2001) }), /2000/);
});

test("explainImage times out with a TimeoutError", async () => {
  const hanging = loadVision((_endpoint, _token, init) => new Promise((_, reject) => {
    init.signal.addEventListener("abort", () => { const error = new Error("aborted"); error.name = "AbortError"; reject(error); });
  }));
  const file = new File([new Uint8Array([1])], "a.png", { type: "image/png" });
  await assert.rejects(hanging.explainImage("s", { uri: "u", file }, { mode: "explain" }, undefined, 20), { name: "TimeoutError" });
});

test("error messages keep the API's Vietnamese detail", () => {
  assert.match(vision.visionErrorMessage(new ApiError(404, "Not Found")), /chưa được bật/);
  assert.equal(vision.visionErrorMessage(new ApiError(429, "Đã chạm giới hạn gọi Gemini.")), "Đã chạm giới hạn gọi Gemini.");
  const timeout = new Error("x");
  timeout.name = "TimeoutError";
  assert.match(vision.visionErrorMessage(timeout), /quá lâu/);
});

test("pickImage reports denied camera permission and canceled picks", async () => {
  const api = loadVision(undefined, {
    requestCameraPermissionsAsync: async () => ({ granted: false }),
    launchImageLibraryAsync: async (options) => {
      assert.deepEqual([...options.mediaTypes], ["images"]);
      return { canceled: true, assets: null };
    },
  });
  assert.equal((await api.pickImage("camera")).kind, "denied");
  assert.equal((await api.pickImage("library")).kind, "canceled");
});

test("image requests carry course context and the reading mode", async () => {
  const calls = [];
  const api = loadVision(async (endpoint, _token, init) => {
    calls.push({ endpoint, body: init.body });
    return { mode: "transcribe_work", answer: "x", model: "gemini-test", truncated: false, problem: "2x = 4", attempt: "x = 2" };
  });
  const file = new File([new Uint8Array([0xff, 0xd8, 0xff])], "bai.jpg", { type: "image/jpeg" });
  const read = await api.explainImage("s", { uri: "u", file }, { mode: "transcribe_work", courseId: "course-1" });
  assert.equal(calls[0].endpoint, "/tutor/image");
  assert.equal(calls[0].body.get("mode"), "transcribe_work");
  assert.equal(calls[0].body.get("course_id"), "course-1");
  assert.equal(read.problem, "2x = 4");
  assert.equal(read.attempt, "x = 2");
  assert.equal(api.quizFromImage, undefined);
});

test("only reading tasks run without the trained tutor", () => {
  const byTask = Object.fromEntries(vision.imageTasks.map((item) => [item.task, item.tutor]));
  assert.deepEqual({ ...byTask }, { explain: false, transcribe: false, correct: true, quiz: true });
});

test("image results become notes in the chosen course without extra footer text", () => {
  const date = new Date(2026, 11, 15);
  const reply = { mode: "transcribe", answer: "  Định lý Pytago  ", model: "gemini-test", truncated: false };
  const note = vision.imageNoteInput(reply, { courseId: "c1", date });
  assert.equal(note.course_id, "c1");
  assert.match(note.title, /^Chép từ ảnh \(Gemini\) · /);
  assert.equal(note.content, "Định lý Pytago");
  const asked = vision.imageNoteInput({ ...reply, mode: "explain" }, { question: "câu   2\nphần b", date });
  assert.equal(asked.title, "Giải thích ảnh (Gemini): câu 2 phần b");
  assert.equal(asked.course_id, null);
  const long = vision.imageNoteInput(reply, { question: "x".repeat(500), date });
  assert.ok(Array.from(long.title).length <= 160);
});

test("chặn tệp đổi đuôi thành ảnh trên web", async () => {
  const vision = loadVision();
  const bytes = (...xs) => new Uint8Array([...xs, ...new Array(16).fill(0)].slice(0, 16));
  const ascii = (text) => Array.from(text, (c) => c.charCodeAt(0));
  assert.equal(vision.looksLikeImage(bytes(0xff, 0xd8, 0xff, 0xe0)), true);
  assert.equal(vision.looksLikeImage(bytes(0x89, ...ascii("PNG"))), true);
  assert.equal(vision.looksLikeImage(bytes(...ascii("RIFF"), 0, 0, 0, 0, ...ascii("WEBP"))), true);
  assert.equal(vision.looksLikeImage(bytes(0, 0, 0, 0x18, ...ascii("ftypheic"))), true);
  assert.equal(vision.looksLikeImage(bytes(...ascii("Day la van ban"))), false);
  const fake = new File(["Đây là tệp văn bản"], "anh.png", { type: "image/png" });
  assert.match(await vision.checkImageContent({ uri: "blob:x", file: fake }), /không phải ảnh thật/);
  const real = new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10])], "anh.png", { type: "image/png" });
  assert.equal(await vision.checkImageContent({ uri: "blob:x", file: real }), null);
});
