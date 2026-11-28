const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/documents.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

class ApiError extends Error {
  constructor(status, message = "Server error") {
    super(message);
    this.status = status;
  }
}

function loadDocuments({
  request = async () => undefined,
  requestBlob = async () => undefined,
  requestBytes = async () => new Uint8Array(),
  sharing = {},
  fileSystem = {},
  globals = {},
} = {}) {
  const context = {
    exports: {},
    require(name) {
      if (name === "./api") return {
        ApiError, request, requestBlob, requestBytes,
      };
      if (name === "expo-sharing") return sharing;
      if (name === "expo-file-system") return fileSystem;
      assert.fail(`Unexpected module: ${name}`);
    },
    Error,
    ...globals,
  };
  vm.runInNewContext(compiled, context, { filename: sourcePath });
  return context.exports;
}

const document = {
  id: "document-1", original_name: "Bài giảng.pdf", media_type: "application/pdf",
  size_bytes: 24, course_id: "course-1", uploaded_at: "2026-10-25T00:00:00Z",
};

test("global and course-filtered lists preserve authentication, results and cancellation", async () => {
  const calls = [];
  const expected = [document];
  const { documentApi } = loadDocuments({ request: async (...args) => {
    calls.push(args);
    return expected;
  } });
  const controller = new AbortController();
  assert.equal(await documentApi.list("private-token", undefined, controller.signal), expected);
  assert.equal(await documentApi.list("private-token", "môn /?#+%", controller.signal), expected);
  assert.equal(calls[0][0], "/documents");
  assert.equal(calls[1][0], `/documents?course_id=${encodeURIComponent("môn /?#+%")}`);
  for (const [endpoint, token, options] of calls) {
    assert.equal(token, "private-token");
    assert.equal(options.signal, controller.signal);
    assert.equal(options.method, undefined);
    assert.ok(!endpoint.includes("private-token"));
  }
});

test("download passes an encoded document ID and token separately and returns the unchanged Blob", async () => {
  const blob = new Blob([new Uint8Array([0x25, 0x50, 0x44, 0x46, 0, 255])], { type: "application/pdf" });
  const controller = new AbortController();
  let captured;
  const { documentApi } = loadDocuments({ requestBlob: async (...args) => {
    captured = args;
    return blob;
  } });
  assert.equal(await documentApi.download("tài liệu /?%", "private-token", controller.signal), blob);
  assert.equal(captured[0], `/documents/${encodeURIComponent("tài liệu /?%")}/download`);
  assert.equal(captured[1], "private-token");
  assert.equal(captured[2].signal, controller.signal);
  assert.ok(!captured[0].includes("private-token"));
});

test("delete encodes the document ID and sends DELETE without a request body", async () => {
  let captured;
  const { documentApi } = loadDocuments({ request: async (...args) => { captured = args; } });
  assert.equal(await documentApi.remove("document/1?%", "private-token"), undefined);
  assert.equal(captured[0], "/documents/document%2F1%3F%25");
  assert.equal(captured[1], "private-token");
  assert.equal(captured[2].method, "DELETE");
  assert.equal(captured[2].body, undefined);
});

for (const failure of [
  new ApiError(401), new ApiError(403), new ApiError(404),
  new Error("Connection lost"), new DOMException("Cancelled", "AbortError"),
]) {
  test(`document API preserves ${failure.status || failure.name} failures for the UI`, async () => {
    const reject = async () => { throw failure; };
    const { documentApi } = loadDocuments({ request: reject, requestBlob: reject });
    for (const call of [
      () => documentApi.list("token", "course-1"),
      () => documentApi.download("document-1", "token"),
      () => documentApi.remove("document-1", "token"),
    ]) await assert.rejects(call(), (error) => error === failure);
  });
}

test("file validation accepts PDF, DOCX and PPTX, including uppercase and Unicode names", () => {
  const { validateDocumentAsset, documentTypes } = loadDocuments();
  assert.equal(documentTypes.length, 3);
  for (const name of ["Bài giảng.PDF", "lecture.docx", "slides.PPTX", "C:\\notes\\lecture.pdf", "folder/slides.pptx"]) {
    assert.equal(validateDocumentAsset({ name, uri: "file:///cache/file", size: 1 }), null);
  }
  assert.equal(validateDocumentAsset({ name: "lecture.pdf", uri: "file:///cache/file" }), null);
  assert.equal(validateDocumentAsset({ name: `${"📚".repeat(251)}.pdf`, size: 1 }), null);
});

test("file validation rejects unsupported names, misleading extensions and overlong Unicode names", () => {
  const { validateDocumentAsset } = loadDocuments();
  for (const name of ["", "lecture", "lecture.txt", "lecture.pdf.exe", "folder/", `${"📚".repeat(252)}.pdf`]) {
    assert.match(validateDocumentAsset({ name, size: 1 }), /PDF, DOCX hoặc PPTX/);
  }
});

test("file validation rejects both known native and browser empty files", () => {
  const { validateDocumentAsset } = loadDocuments();
  assert.match(validateDocumentAsset({ name: "lecture.pdf", size: 0 }), /Tệp đang trống/);
  assert.match(validateDocumentAsset({ name: "lecture.pdf", size: 10, file: new File([], "lecture.pdf") }), /Tệp đang trống/);
});

test("document errors explain authentication, ownership, missing data and invalid size", () => {
  const { documentErrorMessage } = loadDocuments();
  for (const [status, pattern] of [
    [401, /đăng nhập lại/], [403, /không có quyền/],
    [404, /Không tìm thấy tài liệu hoặc môn học/], [413, /giới hạn dung lượng/],
  ]) assert.match(documentErrorMessage(new ApiError(status)), pattern);
  assert.equal(documentErrorMessage(new ApiError(422, "Invalid file")), "Invalid file");
  assert.equal(documentErrorMessage(new Error("Connection lost")), "Connection lost");
  for (const unknown of [null, undefined, {}, "Unknown failure"]) {
    assert.match(documentErrorMessage(unknown), /Vui lòng thử lại/);
  }
});

function browserHarness({ clickError, appendError } = {}) {
  const calls = [];
  const timers = new Map();
  const anchor = {
    click() { calls.push(["click"]); if (clickError) throw clickError; },
    remove() { calls.push(["remove"]); },
  };
  const api = loadDocuments({ globals: {
    URL: {
      createObjectURL(blob) { calls.push(["createURL", blob]); return "blob:document-content"; },
      revokeObjectURL(url) { calls.push(["revokeURL", url]); },
    },
    document: {
      createElement(name) { assert.equal(name, "a"); return anchor; },
      body: { appendChild(value) {
        assert.equal(value, anchor);
        calls.push(["append"]);
        if (appendError) throw appendError;
      } },
    },
    setTimeout(callback, delay) {
      const id = timers.size + 1;
      timers.set(id, { callback, delay });
      return id;
    },
    clearTimeout(id) { calls.push(["clearTimeout", id]); timers.delete(id); },
  } });
  return { api, anchor, calls, timers };
}

test("browser download uses the supplied Blob, preserves its name and releases the URL on explicit cleanup", () => {
  const { api, anchor, calls, timers } = browserHarness();
  const blob = new Blob(["%PDF-1.7"], { type: "application/pdf" });
  const cleanup = api.saveDocumentBlob(blob, "Bài giảng.pdf");
  assert.equal(calls[0][1], blob);
  assert.equal(anchor.href, "blob:document-content");
  assert.equal(anchor.download, "Bài giảng.pdf");
  assert.deepEqual(calls.map(([name]) => name), ["createURL", "append", "click", "remove"]);
  assert.equal(timers.size, 1);
  cleanup();
  assert.equal(timers.size, 0);
  assert.deepEqual(calls.at(-1), ["revokeURL", "blob:document-content"]);
});

test("browser download releases its Blob URL after the download grace period", () => {
  const { api, calls, timers } = browserHarness();
  api.saveDocumentBlob(new Blob(["data"]), "lecture.docx");
  const timer = timers.values().next().value;
  assert.ok(timer.delay > 0);
  timer.callback();
  assert.deepEqual(calls.at(-1), ["revokeURL", "blob:document-content"]);
});

for (const phase of ["clickError", "appendError"]) {
  test(`browser download ${phase} removes its anchor, revokes the URL and preserves the failure`, () => {
    const failure = new Error("Browser refused download");
    const { api, calls, timers } = browserHarness({ [phase]: failure });
    assert.throws(() => api.saveDocumentBlob(new Blob(["data"]), "lecture.pdf"), (error) => error === failure);
    assert.ok(calls.some(([name]) => name === "remove"));
    assert.ok(calls.some(([name, value]) => name === "revokeURL" && value === "blob:document-content"));
    assert.equal(timers.size, 0);
  });
}

function nativeHarness({ available = true, downloadError, shareError, onDownload, deleteError } = {}) {
  const calls = [];
  const directories = [];
  const files = [];
  class Directory {
    constructor(...parts) {
      this.uri = parts.join("/");
      this.exists = false;
      directories.push(this);
    }
    create() { this.exists = true; calls.push(["createDirectory", this]); }
    delete() {
      calls.push(["deleteDirectory", this]);
      if (deleteError) throw deleteError;
      this.exists = false;
    }
  }
  class NativeFile {
    constructor(folder, name) {
      this.uri = `${folder.uri}/${name}`;
      this.name = name;
      files.push(this);
    }
    create() { calls.push(["createFile", this]); }
    write(bytes) { calls.push(["write", this, bytes]); }
  }
  const api = loadDocuments({
    async requestBytes(...args) {
      calls.push(["download", ...args]);
      if (onDownload) await onDownload(...args);
      if (downloadError) throw downloadError;
      return new Uint8Array([37, 80, 68, 70]);
    },
    sharing: {
      async isAvailableAsync() { calls.push(["isAvailable"]); return available; },
      async shareAsync(...args) {
        calls.push(["share", ...args]);
        if (shareError) throw shareError;
      },
    },
    fileSystem: { Directory, File: NativeFile, Paths: { cache: "file:///private/cache" } },
  });
  return { api, calls, directories, files };
}

test("native downloads use header-only authentication and share the downloaded file with the correct MIME type", async () => {
  const { api, calls, directories, files } = nativeHarness();
  const controller = new AbortController();
  await api.openNativeDocument({ ...document, id: "document/?%" }, "private-token", controller.signal);
  const [, url, sessionId, signal] = calls.find(([name]) => name === "download");
  const [, destination, bytes] = calls.find(([name]) => name === "write");
  assert.equal(url, "/documents/document%2F%3F%25/download");
  assert.ok(!url.includes("private-token"));
  assert.equal(sessionId, "private-token");
  assert.equal(signal, controller.signal);
  assert.deepEqual([...bytes], [37, 80, 68, 70]);
  assert.equal(destination, files[0]);
  const [, shareUrl, shareOptions] = calls.find(([name]) => name === "share");
  assert.equal(shareUrl, destination.uri);
  assert.match(shareUrl, /^file:\/\/\/private\/cache\//);
  assert.ok(!shareUrl.includes("private-token"));
  assert.equal(shareOptions.mimeType, "application/pdf");
  assert.match(shareOptions.dialogTitle, /Mở hoặc lưu/);
  assert.equal(directories[0].exists, true);
  assert.ok(!calls.some(([name]) => name === "deleteDirectory"));
});

test("native document filenames keep supported extensions while removing paths and unsafe characters", async () => {
  const { api, files } = nativeHarness();
  await api.openNativeDocument({
    ...document, original_name: `../folder\\${"📚".repeat(80)}?*.docx`,
    media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  }, "token");
  assert.match(files[0].name, /\.docx$/);
  assert.doesNotMatch(files[0].name, /[<>:"/\\|?*\u0000-\u001f]/);
  assert.ok(!files[0].name.startsWith("."));
  assert.ok(Array.from(files[0].name).length <= 65);
});

test("native file actions report unavailable sharing before creating or downloading a file", async () => {
  const { api, calls, directories } = nativeHarness({ available: false });
  await assert.rejects(api.openNativeDocument(document, "token"), /Thiết bị chưa hỗ trợ/);
  assert.equal(directories.length, 0);
  assert.ok(!calls.some(([name]) => name === "download" || name === "share"));
});

test("already cancelled native actions do not create, download or share files", async () => {
  const { api, calls, directories } = nativeHarness();
  const controller = new AbortController();
  controller.abort();
  await api.openNativeDocument(document, "token", controller.signal);
  assert.equal(directories.length, 0);
  assert.ok(!calls.some(([name]) => name === "download" || name === "share"));
});

test("native cancellation after download prevents writing and sharing", async () => {
  const controller = new AbortController();
  const { api, calls, directories } = nativeHarness({ onDownload: () => controller.abort() });
  await api.openNativeDocument(document, "token", controller.signal);
  assert.equal(directories[0].exists, false);
  assert.ok(!calls.some(([name]) => name === "createFile"));
  assert.ok(!calls.some(([name]) => name === "share"));
});

for (const phase of ["downloadError", "shareError"]) {
  test(`native ${phase} cleans its private cache and hides raw transport errors`, async () => {
    const { api, calls, directories } = nativeHarness({ [phase]: new Error("Raw error containing private-token") });
    await assert.rejects(api.openNativeDocument(document, "private-token"), (error) => {
      assert.match(error.message, /Không thể tải hoặc mở tài liệu/);
      assert.ok(!error.message.includes("private-token"));
      return true;
    });
    assert.equal(directories[0].exists, false);
    if (phase === "shareError") assert.ok(calls.some(([name]) => name === "deleteDirectory"));
    if (phase === "downloadError") assert.ok(!calls.some(([name]) => name === "share"));
  });
}

test("failed native cache cleanup does not hide the actionable download error", async () => {
  const { api } = nativeHarness({ downloadError: new Error("Download failed"), deleteError: new Error("Cache unavailable") });
  await assert.rejects(api.openNativeDocument(document, "token"), /Không thể tải hoặc mở tài liệu/);
});
