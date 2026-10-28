const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const sourcePath = path.join(__dirname, "../src/lib/api.ts");
const compiled = ts.transpileModule(fs.readFileSync(sourcePath, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;

function loadApi(fetch, platform = "web", { fileSystem, formData = FormData } = {}) {
  const context = {
    exports: {},
    require: (name) => {
      if (name === "expo-file-system") return fileSystem;
      assert.equal(name, "react-native");
      return { Platform: { OS: platform } };
    },
    process: { env: {} },
    Error,
    FormData: formData,
    fetch,
  };
  vm.runInNewContext(compiled, context, { filename: sourcePath });
  return context.exports;
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

test("successful requests preserve JSON, auth, custom headers and body", async () => {
  let captured;
  const api = loadApi(async (url, init) => {
    captured = { url, init };
    return jsonResponse({ id: "course-1" }, 201);
  });
  const body = JSON.stringify({ title: "Math" });
  assert.deepEqual(
    await api.request("/courses", "token", {
      method: "POST", body, headers: { "X-Request-ID": "request-1" },
    }),
    { id: "course-1" },
  );
  assert.equal(captured.url, "http://localhost:8000/api/v1/courses");
  assert.equal(captured.init.headers.Authorization, "Bearer token");
  assert.equal(captured.init.headers["Content-Type"], "application/json");
  assert.equal(captured.init.headers["X-Request-ID"], "request-1");
  assert.equal(captured.init.body, body);
});

test("204 delete succeeds without parsing a response body", async () => {
  const api = loadApi(async () => new Response(null, { status: 204 }));
  assert.equal(await api.request("/courses/course-1", "token", { method: "DELETE" }), undefined);
});

for (const status of [400, 401, 403, 404, 409]) {
  test(`HTTP ${status} exposes status and the server detail`, async () => {
    const api = loadApi(async () => jsonResponse({ detail: "Readable server error" }, status));
    await assert.rejects(api.request("/courses"), (error) => {
      assert.ok(error instanceof api.ApiError);
      assert.equal(error.name, "ApiError");
      assert.equal(error.status, status);
      assert.equal(error.message, "Readable server error");
      return true;
    });
  });
}

test("FastAPI validation errors become readable messages", async () => {
  const api = loadApi(async () => jsonResponse({ detail: [
    { loc: ["body", "title"], msg: "Field required", type: "missing" },
    { loc: ["body", "subject"], msg: "String should have at most 120 characters" },
    null,
  ] }, 422));
  await assert.rejects(api.request("/courses"), (error) => {
    assert.equal(error.status, 422);
    assert.equal(error.message, "Field required; String should have at most 120 characters");
    assert.ok(!error.message.includes("[object Object]"));
    return true;
  });
});

test("unrecognized details and non-JSON error responses have readable fallbacks", async () => {
  for (const response of [
    jsonResponse({ detail: { unexpected: "error" } }, 500),
    jsonResponse({ detail: [{ unexpected: "error" }] }, 500),
    new Response("Server unavailable", { status: 500 }),
  ]) {
    const api = loadApi(async () => response);
    await assert.rejects(api.request("/courses"), (error) => {
      assert.equal(error.status, 500);
      assert.match(error.message, /HTTP 500/);
      assert.ok(!error.message.includes("[object Object]"));
      return true;
    });
  }
});

test("network failures explain that the user can check the connection and retry", async () => {
  const api = loadApi(async () => { throw new TypeError("Failed to fetch"); });
  await assert.rejects(api.request("/courses"), /kiểm tra kết nối mạng và thử lại/);
});

test("request cancellation preserves the original AbortError", async () => {
  const abortError = new DOMException("Cancelled", "AbortError");
  const api = loadApi(async () => { throw abortError; });
  await assert.rejects(api.request("/courses"), (error) => error === abortError);
});

test("authenticated 401 responses notify session management without affecting anonymous login errors", async () => {
  const api = loadApi(async () => jsonResponse({ detail: "Expired" }, 401));
  let notifications = 0;
  api.setUnauthorizedHandler(() => { notifications++; });
  await assert.rejects(api.request("/courses", "expired-token"), /Expired/);
  assert.equal(notifications, 1);
  await assert.rejects(api.request("/auth/login", null, { method: "POST" }), /Expired/);
  assert.equal(notifications, 1);
  api.setUnauthorizedHandler(null);
});

test("document uploads keep FormData without a JSON Content-Type", async () => {
  let captured;
  const api = loadApi(async (_url, init) => {
    captured = init;
    return jsonResponse({ id: "document-1" });
  });
  const file = new File(["hello"], "hello.txt", { type: "text/plain" });
  assert.deepEqual(await api.uploadFile("token", {
    name: "hello.txt", uri: "blob:hello", file,
  }), { id: "document-1" });
  assert.ok(captured.body instanceof FormData);
  assert.equal(captured.body.get("file").name, "hello.txt");
  assert.equal(captured.body.get("course_id"), null);
  assert.equal(captured.headers["Content-Type"], undefined);
  assert.equal(captured.headers.Authorization, "Bearer token");
});

test("document uploads attach the selected course to the multipart request", async () => {
  let captured;
  const api = loadApi(async (url, init) => {
    captured = { url, init };
    return jsonResponse({ id: "document-1", course_id: "course-2" }, 201);
  });
  const file = new File(["%PDF-1.7"], "lecture.pdf", { type: "application/pdf" });
  assert.deepEqual(await api.uploadFile("token", {
    name: "lecture.pdf", uri: "blob:lecture", file,
  }, "course-2"), { id: "document-1", course_id: "course-2" });
  assert.equal(captured.url, "http://localhost:8000/api/v1/documents");
  assert.equal(captured.init.method, "POST");
  assert.equal(captured.init.body.get("course_id"), "course-2");
  assert.equal(captured.init.body.get("file").name, "lecture.pdf");
  assert.equal(captured.init.headers["Content-Type"], undefined);
});

function loadExpoMultipart() {
  const expoRoot = path.dirname(require.resolve("expo/package.json"));
  function load(relativePath, modules = {}) {
    const filename = path.join(expoRoot, relativePath);
    const source = ts.transpileModule(fs.readFileSync(filename, "utf8"), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
    }).outputText;
    const context = {
      exports: {}, Blob, TextEncoder, Uint8Array,
      require(name) {
        assert.ok(Object.hasOwn(modules, name), `Unexpected module: ${name}`);
        return modules[name];
      },
    };
    vm.runInNewContext(source, context, { filename });
    return context.exports;
  }
  const { installFormDataPatch } = load("src/winter/FormData.ts");
  class NativeFormData {
    constructor() { this._parts = []; }
  }
  const formData = installFormDataPatch(NativeFormData);
  const { convertFormDataAsync } = load("src/winter/fetch/convertFormData.ts", {
    "../../utils/blobUtils": load("src/utils/blobUtils.ts"),
  });
  return { formData, convertFormDataAsync };
}

for (const platform of ["android", "ios"]) {
  test(`${platform} upload serializes native file bytes, original name and course with Expo fetch`, async () => {
    const { formData, convertFormDataAsync } = loadExpoMultipart();
    const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0, 255]);
    const asset = {
      name: "Bài giảng.pdf", mimeType: "application/pdf",
      uri: platform === "android"
        ? "content://com.android.providers.downloads.documents/document/42"
        : "file:///cache/DocumentPicker/generated-uuid.pdf",
    };
    let reads = 0;
    let captured;
    class NativeFile {
      constructor(uri) { assert.equal(uri, asset.uri); }
      get name() { return "generated-uuid.pdf"; }
      get type() { return "application/octet-stream"; }
      async bytes() { reads++; return bytes; }
    }
    const api = loadApi(async (url, init) => {
      captured = { url, init };
      const { body } = await convertFormDataAsync(init.body, "test-boundary");
      const prefix = Buffer.from(
        `--test-boundary\r\ncontent-disposition: form-data; name="file"; filename="${encodeURIComponent(asset.name)}"\r\ncontent-type: application/pdf\r\n\r\n`,
      );
      const suffix = Buffer.from(
        '\r\n--test-boundary\r\ncontent-disposition: form-data; name="course_id"\r\n\r\ncourse-2\r\n--test-boundary--\r\n',
      );
      assert.deepEqual(Buffer.from(body), Buffer.concat([prefix, bytes, suffix]));
      return jsonResponse({ id: "document-1", course_id: "course-2" }, 201);
    }, platform, { fileSystem: { File: NativeFile }, formData });

    assert.deepEqual(await api.uploadFile("private-token", asset, "course-2"), {
      id: "document-1", course_id: "course-2",
    });
    assert.equal(reads, 1);
    assert.equal(captured.url, `http://${platform === "android" ? "10.0.2.2" : "localhost"}:8000/api/v1/documents`);
    assert.equal(captured.init.method, "POST");
    assert.equal(captured.init.headers.Authorization, "Bearer private-token");
    assert.equal(captured.init.headers["Content-Type"], undefined);

    const legacyBody = new formData();
    legacyBody.append("file", { uri: asset.uri, name: asset.name, type: asset.mimeType });
    await assert.rejects(convertFormDataAsync(legacyBody), /Unsupported FormDataPart implementation/);
  });
}

test("file requests preserve binary content and media type with header-only authentication", async () => {
  let captured;
  const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x00, 0xff]);
  const api = loadApi(async (url, init) => {
    captured = { url, init };
    return new Response(bytes, { headers: { "Content-Type": "application/pdf" } });
  });
  const blob = await api.requestBlob("/documents/document-1/download", "private-token", {
    headers: { Accept: "application/pdf" },
  });
  assert.ok(blob instanceof Blob);
  assert.equal(blob.type, "application/pdf");
  assert.deepEqual(new Uint8Array(await blob.arrayBuffer()), bytes);
  assert.equal(captured.url, "http://localhost:8000/api/v1/documents/document-1/download");
  assert.ok(!captured.url.includes("private-token"));
  assert.equal(captured.init.headers.Authorization, "Bearer private-token");
  assert.equal(captured.init.headers.Accept, "application/pdf");
  assert.equal(captured.init.headers["Content-Type"], undefined);
});

for (const status of [401, 403, 404]) {
  test(`file HTTP ${status} uses the same structured API errors`, async () => {
    const api = loadApi(async () => jsonResponse({ detail: "Document unavailable" }, status));
    await assert.rejects(api.requestBlob("/documents/document-1/download", "token"), (error) => {
      assert.ok(error instanceof api.ApiError);
      assert.equal(error.status, status);
      assert.equal(error.message, "Document unavailable");
      return true;
    });
  });
}

test("file request network failures explain how to retry", async () => {
  const api = loadApi(async () => { throw new TypeError("Failed to fetch"); });
  await assert.rejects(
    api.requestBlob("/documents/document-1/download", "token"),
    /kiểm tra kết nối mạng và thử lại/,
  );
});

test("file request cancellation forwards the signal and preserves AbortError", async () => {
  const controller = new AbortController();
  controller.abort();
  const abortError = new DOMException("Cancelled", "AbortError");
  let captured;
  const api = loadApi(async (_url, init) => {
    captured = init;
    throw abortError;
  });
  await assert.rejects(
    api.requestBlob("/documents/document-1/download", "token", { signal: controller.signal }),
    (error) => error === abortError,
  );
  assert.equal(captured.signal, controller.signal);
});
