import { ApiError, request, type Note } from "./api";

export type NoteInput = Pick<Note, "title" | "content" | "course_id">;
export type NoteFilter = { courseId?: string; unassigned?: boolean };

export function normalizeNoteInput(input: NoteInput): NoteInput {
  return {
    title: input.title.trim(),
    content: input.content,
    course_id: input.course_id?.trim() || null,
  };
}

export function validateNoteInput(input: NoteInput): string | null {
  const data = normalizeNoteInput(input);
  if (!data.title) return "Vui lòng nhập tiêu đề ghi chú.";
  if (Array.from(data.title).length > 160)
    return "Tiêu đề ghi chú không được dài quá 160 ký tự.";
  if (Array.from(data.content).length > 100000)
    return "Nội dung ghi chú không được dài quá 100.000 ký tự.";
  return null;
}

const notePath = (id: string) => `/notes/${encodeURIComponent(id)}`;

export const noteApi = {
  list: (token: string, filter?: NoteFilter, signal?: AbortSignal) => {
    const query = [];
    if (filter?.courseId)
      query.push(`course_id=${encodeURIComponent(filter.courseId)}`);
    if (filter?.unassigned) query.push("unassigned=true");
    return request<Note[]>(
      `/notes${query.length ? `?${query.join("&")}` : ""}`,
      token,
      { signal },
    );
  },
  create: (input: NoteInput, token: string) =>
    request<Note>("/notes", token, {
      method: "POST",
      body: JSON.stringify(normalizeNoteInput(input)),
    }),
  update: (id: string, input: NoteInput, token: string) =>
    request<Note>(notePath(id), token, {
      method: "PATCH",
      body: JSON.stringify(normalizeNoteInput(input)),
    }),
  remove: (id: string, token: string) =>
    request<void>(notePath(id), token, { method: "DELETE" }),
};

export function noteErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401)
      return "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 403)
      return "Bạn không có quyền truy cập hoặc chỉnh sửa ghi chú này.";
    if (error.status === 404)
      return "Không tìm thấy ghi chú hoặc môn học, hoặc bạn không có quyền truy cập.";
    if (error.status === 422)
      return "Dữ liệu ghi chú không hợp lệ. Vui lòng kiểm tra tiêu đề, nội dung và môn học.";
  }
  return error instanceof Error
    ? error.message
    : "Không thể xử lý ghi chú. Vui lòng thử lại.";
}
