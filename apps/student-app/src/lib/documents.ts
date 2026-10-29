import type { DocumentPickerAsset } from "expo-document-picker";
import { ApiError, baseUrl, request, requestBlob, type Document } from "./api";

export const documentTypes = [
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation",
];

const documentPath = (id: string) => `/documents/${encodeURIComponent(id)}`;
const downloadPath = (id: string) => `${documentPath(id)}/download`;

export const documentApi = {
  list: (token: string, courseId?: string, signal?: AbortSignal) =>
    request<Document[]>(
      `/documents${courseId ? `?course_id=${encodeURIComponent(courseId)}` : ""}`,
      token,
      { signal },
    ),
  download: (id: string, token: string, signal?: AbortSignal) =>
    requestBlob(downloadPath(id), token, { signal }),
  remove: (id: string, token: string) =>
    request<void>(documentPath(id), token, { method: "DELETE" }),
  index: (id: string, token: string, reindex = false) =>
    request<Document>(`${documentPath(id)}/index?reindex=${reindex}`, token, { method: "POST" }),
};

export function validateDocumentAsset(asset: DocumentPickerAsset): string | null {
  const name = asset.name.replace(/\\/g, "/").split("/").pop() || "";
  if (!/\.(pdf|docx|pptx)$/i.test(name) || Array.from(name).length > 255)
    return "Vui lòng chọn tệp PDF, DOCX hoặc PPTX có tên tối đa 255 ký tự.";
  if (asset.size === 0 || asset.file?.size === 0)
    return "Tệp đang trống. Vui lòng chọn tệp có nội dung.";
  return null;
}

export function documentErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401)
      return "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 403) return "Bạn không có quyền truy cập tài liệu này.";
    if (error.status === 404)
      return "Không tìm thấy tài liệu hoặc môn học, hoặc bạn không có quyền truy cập.";
    if (error.status === 413)
      return "Tệp trống hoặc vượt giới hạn dung lượng cho phép. Vui lòng chọn tệp khác.";
  }
  return error instanceof Error
    ? error.message
    : "Không thể xử lý tài liệu. Vui lòng thử lại.";
}

// The browser receives a local Blob URL, never an API URL containing credentials.
export function saveDocumentBlob(blob: Blob, filename: string): () => void {
  const url = URL.createObjectURL(blob);
  const anchor = globalThis.document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  try {
    globalThis.document.body.appendChild(anchor);
    anchor.click();
  } catch (error) {
    URL.revokeObjectURL(url);
    throw error;
  } finally {
    anchor.remove();
  }
  const timer = setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return () => {
    clearTimeout(timer);
    URL.revokeObjectURL(url);
  };
}

export async function openNativeDocument(
  document: Document,
  token: string,
  signal?: AbortSignal,
): Promise<void> {
  const [sharing, { Directory, File, Paths }] = await Promise.all([
    import("expo-sharing"),
    import("expo-file-system"),
  ]);
  if (!(await sharing.isAvailableAsync()))
    throw new Error("Thiết bị chưa hỗ trợ mở hoặc lưu tệp qua bảng chia sẻ.");
  if (signal?.aborted) return;

  const folder = new Directory(
    Paths.cache,
    `study-document-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
  );
  const sanitized = document.original_name
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_")
    .replace(/^\.+/, "_");
  const dot = sanitized.lastIndexOf(".");
  const name = `${Array.from(sanitized.slice(0, dot)).slice(0, 60).join("")}${sanitized.slice(dot)}`;
  const file = new File(folder, name);
  try {
    folder.create();
    await File.downloadFileAsync(`${baseUrl}${downloadPath(document.id)}`, file, {
      headers: { Authorization: `Bearer ${token}` },
      signal,
    });
    if (signal?.aborted) {
      folder.delete();
      return;
    }
    await sharing.shareAsync(file.uri, {
      mimeType: document.media_type,
      dialogTitle: "Mở hoặc lưu tài liệu",
    });
    // Keep the cache file available while the receiving app reads it.
  } catch {
    try { if (folder.exists) folder.delete(); } catch { /* Best-effort partial cache cleanup. */ }
    throw new Error("Không thể tải hoặc mở tài liệu. Vui lòng kiểm tra kết nối, quyền truy cập và ứng dụng đọc tệp rồi thử lại.");
  }
}
