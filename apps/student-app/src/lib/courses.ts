import { ApiError, request, type Course } from "./api";

export type CourseInput = Pick<Course, "title" | "subject" | "description">;

export function normalizeCourseInput(input: CourseInput): CourseInput {
  return {
    title: input.title.trim(),
    subject: input.subject.trim() || "Cá nhân",
    description: input.description.trim(),
  };
}

export function validateCourseInput(input: CourseInput): string | null {
  const data = normalizeCourseInput(input);
  if (!data.title) return "Vui lòng nhập tên môn học.";
  if (Array.from(data.title).length > 120)
    return "Tên môn học không được dài quá 120 ký tự.";
  if (Array.from(data.subject).length > 120)
    return "Lĩnh vực không được dài quá 120 ký tự.";
  if (Array.from(data.description).length > 2000)
    return "Mô tả không được dài quá 2.000 ký tự.";
  return null;
}

const coursePath = (id: string) => `/courses/${encodeURIComponent(id)}`;

export const courseApi = {
  list: (token: string, signal?: AbortSignal) =>
    request<Course[]>("/courses", token, { signal }),
  get: (id: string, token: string, signal?: AbortSignal) =>
    request<Course>(coursePath(id), token, { signal }),
  create: (input: CourseInput, token: string) =>
    request<Course>("/courses", token, {
      method: "POST",
      body: JSON.stringify(normalizeCourseInput(input)),
    }),
  update: (id: string, input: CourseInput, token: string) =>
    request<Course>(coursePath(id), token, {
      method: "PATCH",
      body: JSON.stringify(normalizeCourseInput(input)),
    }),
  remove: (id: string, token: string) =>
    request<void>(coursePath(id), token, { method: "DELETE" }),
};

export function courseErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401)
      return "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 403) return "Bạn không có quyền thực hiện thao tác này.";
    if (error.status === 404)
      return "Môn học không tồn tại hoặc bạn không có quyền truy cập.";
  }
  return error instanceof Error
    ? error.message
    : "Không thể thực hiện thao tác. Vui lòng thử lại.";
}
