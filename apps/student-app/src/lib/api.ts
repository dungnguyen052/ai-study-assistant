import { Platform } from "react-native";
import type { DocumentPickerAsset } from "expo-document-picker";

export type User = {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
};
export type Course = {
  id: string;
  title: string;
  subject: string;
  description: string;
  created_at: string;
};
export type Note = {
  id: string;
  title: string;
  content: string;
  course_id: string | null;
  updated_at: string;
};
export type Document = {
  id: string;
  original_name: string;
  size_bytes: number;
  media_type: string;
  course_id: string | null;
  processing_status: "pending" | "unprocessed" | "ready" | "empty" | "failed" | "unsupported";
  processing_error: string | null;
  indexing_status: "pending" | "processing" | "ready" | "failed";
  indexing_error: string | null;
  embedding_model: string | null;
  embedding_dimensions: number | null;
  uploaded_at: string;
};

const URL_ROOT = (
  Platform.OS === "android"
    ? (process.env.EXPO_PUBLIC_API_URL_ANDROID ?? "http://10.0.2.2:8000/api/v1")
    : (process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000/api/v1")
).replace(/\/$/, "");

let unauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null) {
  unauthorizedHandler = handler;
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function getErrorMessage(detail: unknown, status: number): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.flatMap((issue: unknown) => {
      if (typeof issue === "string") return issue.trim() ? [issue] : [];
      if (!issue || typeof issue !== "object" || !("msg" in issue)) return [];
      return typeof issue.msg === "string" && issue.msg.trim()
        ? [issue.msg]
        : [];
    });
    if (messages.length) return messages.join("; ");
  }
  return `Không thể hoàn tất yêu cầu (HTTP ${status}). Vui lòng thử lại.`;
}

async function requestResponse(
  endpoint: string,
  token?: string | null,
  init?: RequestInit,
): Promise<Response> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init?.body && !(init.body instanceof FormData))
    headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await fetch(`${URL_ROOT}${endpoint}`, {
      ...init,
      headers: { ...headers, ...init?.headers },
    });
  } catch (error) {
    if (error instanceof Error && error.name === "AbortError") throw error;
    throw new Error(
      "Không thể kết nối đến máy chủ. Vui lòng kiểm tra kết nối mạng và thử lại.",
    );
  }
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    if (response.status === 401 && token) unauthorizedHandler?.();
    throw new ApiError(
      response.status,
      getErrorMessage(error?.detail, response.status),
    );
  }
  return response;
}

export async function request<T>(
  endpoint: string,
  token?: string | null,
  init?: RequestInit,
): Promise<T> {
  const response = await requestResponse(endpoint, token, init);
  return response.status === 204
    ? (undefined as T)
    : ((await response.json()) as T);
}

export async function requestBlob(
  endpoint: string,
  token: string,
  init?: RequestInit,
): Promise<Blob> {
  const response = await requestResponse(endpoint, token, init);
  return response.blob();
}

export async function uploadFile(
  token: string,
  asset: DocumentPickerAsset,
  courseId?: string,
): Promise<Document> {
  const form = new FormData();
  if (Platform.OS === "web" && asset.file) {
    form.append("file", asset.file, asset.name);
  } else {
    const { File } = await import("expo-file-system");
    const file = new File(asset.uri);
    // Expo fetch reads bytes(), while the picker cache URI has a generated name.
    form.append("file", {
      name: asset.name,
      type: asset.mimeType ?? (file.type || "application/octet-stream"),
      bytes: () => file.bytes(),
    } as unknown as Blob);
  }
  if (courseId !== undefined) form.append("course_id", courseId);
  return request<Document>("/documents", token, { method: "POST", body: form });
}

export const baseUrl = URL_ROOT;
