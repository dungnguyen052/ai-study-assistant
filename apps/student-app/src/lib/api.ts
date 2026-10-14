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
  uploaded_at: string;
};

const URL_ROOT = (
  Platform.OS === "android"
    ? (process.env.EXPO_PUBLIC_API_URL_ANDROID ?? "http://10.0.2.2:8000/api/v1")
    : (process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000/api/v1")
).replace(/\/$/, "");

export async function request<T>(
  endpoint: string,
  token?: string | null,
  init?: RequestInit,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init?.body && !(init.body instanceof FormData))
    headers["Content-Type"] = "application/json";
  const response = await fetch(`${URL_ROOT}${endpoint}`, {
    ...init,
    headers: { ...headers, ...init?.headers },
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(
      error?.detail ?? `Lỗi kết nối API (HTTP ${response.status})`,
    );
  }
  return response.status === 204
    ? (undefined as T)
    : ((await response.json()) as T);
}

export async function uploadFile(
  token: string,
  asset: DocumentPickerAsset,
): Promise<Document> {
  const form = new FormData();
  if (Platform.OS === "web" && asset.file) {
    form.append("file", asset.file, asset.name);
  } else {
    form.append("file", {
      uri: asset.uri,
      name: asset.name,
      type: asset.mimeType ?? "application/octet-stream",
    } as unknown as Blob);
  }
  return request<Document>("/documents", token, { method: "POST", body: form });
}

export const baseUrl = URL_ROOT;
