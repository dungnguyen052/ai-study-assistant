import { ApiError, request, type Course, type Document } from "./api";

export type Citation = {
  label: string; chunk_id: string; document_id: string; document_name: string;
  page_number: number | null; chunk_index: number; excerpt: string; similarity: number;
};
export type ChatMessage = {
  id: string; role: "user" | "assistant"; content: string; model: string | null;
  created_at: string; citations: Citation[];
};
export type Conversation = {
  id: string; title: string; course_id: string | null; document_id: string | null;
  created_at: string; updated_at: string; messages: ChatMessage[];
};
export type Summary = { content: string; model: string; citations: Citation[] };

const conversationPath = (id: string) => `/conversations/${encodeURIComponent(id)}`;
export const aiApi = {
  list: (token: string, signal?: AbortSignal) => request<Conversation[]>("/conversations", token, { signal }),
  get: (id: string, token: string, signal?: AbortSignal) => request<Conversation>(conversationPath(id), token, { signal }),
  create: (input: { title: string; course_id?: string; document_id?: string }, token: string) =>
    request<Conversation>("/conversations", token, { method: "POST", body: JSON.stringify(input) }),
  remove: (id: string, token: string) => request<void>(conversationPath(id), token, { method: "DELETE" }),
  send: (id: string, content: string, mode: "question" | "explain", token: string) =>
    request<ChatMessage>(`${conversationPath(id)}/messages`, token, { method: "POST", body: JSON.stringify({ content: content.trim(), mode }) }),
  summarize: (documentId: string, token: string) =>
    request<Summary>(`/documents/${encodeURIComponent(documentId)}/summary`, token, { method: "POST" }),
};

export function aiErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return "Dịch vụ AI đang vượt quota. Vui lòng thử lại sau.";
    if (error.status === 503) return "Dịch vụ AI chưa cấu hình hoặc đang tạm thời không khả dụng.";
    if (error.status === 404) return "Không tìm thấy nội dung hoặc bạn không có quyền truy cập.";
    if (error.status === 409) return "Tài liệu chưa sẵn sàng cho AI.";
  }
  return error instanceof Error ? error.message : "Không thể hoàn tất yêu cầu AI.";
}

export function scopeLabel(conversation: Conversation, courses: Course[], documents: Document[]): string {
  if (conversation.document_id) return documents.find((item) => item.id === conversation.document_id)?.original_name ?? "Tài liệu đã xóa";
  if (conversation.course_id) return courses.find((item) => item.id === conversation.course_id)?.title ?? "Môn học đã xóa";
  return "Tất cả tài liệu";
}
