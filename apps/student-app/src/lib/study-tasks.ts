import { ApiError, request } from "./api";

export type StudyTaskInput = {
  title: string;
  course_id: string | null;
  deadline: string | null;
};

export type StudyTask = StudyTaskInput & {
  id: string;
  completed: boolean;
  created_at: string;
  updated_at: string;
};

export type StudyTaskPage = { items: StudyTask[]; has_more: boolean; has_due_today: boolean | null };

type StudyTaskFilter = {
  completed?: boolean;
  limit?: number;
  offset?: number;
  courseId?: string;
  today?: string;
};

type StudyTaskUpdate = Partial<StudyTaskInput & Pick<StudyTask, "completed">>;

const taskPath = "/study-tasks";
const itemPath = (id: string) => `${taskPath}/${encodeURIComponent(id)}`;

export const studyTaskApi = {
  list(token: string, filter: StudyTaskFilter = {}, signal?: AbortSignal) {
    const query = new URLSearchParams();
    if (filter.completed !== undefined) query.set("completed", String(filter.completed));
    if (filter.limit !== undefined) query.set("limit", String(filter.limit));
    if (filter.offset !== undefined) query.set("offset", String(filter.offset));
    if (filter.courseId !== undefined) query.set("course_id", filter.courseId);
    if (filter.today !== undefined) query.set("today", filter.today);
    const search = query.toString();
    return request<StudyTaskPage>(`${taskPath}${search ? `?${search}` : ""}`, token, { signal });
  },
  create({ title, course_id, deadline }: StudyTaskInput, token: string) {
    return request<StudyTask>(taskPath, token, {
      method: "POST",
      body: JSON.stringify({ title: title.trim(), course_id, deadline }),
    });
  },
  update(id: string, { title, course_id, deadline, completed }: StudyTaskUpdate, token: string) {
    return request<StudyTask>(itemPath(id), token, {
      method: "PATCH",
      body: JSON.stringify({ title: title?.trim(), course_id, deadline, completed }),
    });
  },
  remove(id: string, token: string) {
    return request<void>(itemPath(id), token, { method: "DELETE" });
  },
};

export function studyTaskErrorMessage(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Phiên đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 403 || error.status === 404) return "Không tìm thấy nhiệm vụ hoặc môn học.";
    if (error.status === 422) return "Thông tin nhiệm vụ chưa hợp lệ. Hãy kiểm tra và thử lại.";
  }
  return error instanceof Error ? error.message : "Không thể xử lý nhiệm vụ. Vui lòng thử lại.";
}

function dateKey(year: number, month: number, day: number) {
  return `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

export function getLocalDateKey(now = new Date()) {
  return dateKey(now.getFullYear(), now.getMonth() + 1, now.getDate());
}

function isCalendarDate(year: number, month: number, day: number) {
  if (year === 0 || month < 1 || month > 12 || day < 1) return false;
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const monthLengths = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return day <= monthLengths[month - 1];
}

export function parseStudyTaskDate(text: string): string | null | undefined {
  const value = text.trim();
  if (!value) return null;
  const match = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(value);
  if (!match) return undefined;
  const [, day, month, year] = match.map(Number);
  return isCalendarDate(year, month, day) ? dateKey(year, month, day) : undefined;
}

export function formatStudyTaskDate(value: string | null) {
  return value ? value.split("-").reverse().join("/") : "";
}

export function validateStudyTaskInput({ title, deadline }: StudyTaskInput) {
  const name = title.trim();
  if (!name) return "Vui lòng nhập tên nhiệm vụ.";
  if (Array.from(name).length > 160) return "Tên nhiệm vụ không được dài quá 160 ký tự.";
  if (deadline !== null) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(deadline);
    if (!match || !isCalendarDate(Number(match[1]), Number(match[2]), Number(match[3]))) {
      return "Vui lòng nhập ngày hợp lệ theo dạng ngày/tháng/năm.";
    }
  }
  return null;
}

export function groupStudyTasks(tasks: readonly StudyTask[], today: string) {
  const groups = { overdue: [] as StudyTask[], today: [] as StudyTask[], upcoming: [] as StudyTask[], undated: [] as StudyTask[] };
  for (const task of tasks) {
    if (task.completed) continue;
    if (task.deadline === null) groups.undated.push(task);
    else if (task.deadline === today) groups.today.push(task);
    else if (task.deadline < today) groups.overdue.push(task);
    else groups.upcoming.push(task);
  }
  const byDeadline = (a: StudyTask, b: StudyTask) => (a.deadline ?? "").localeCompare(b.deadline ?? "");
  groups.overdue.sort(byDeadline);
  groups.upcoming.sort(byDeadline);
  return groups;
}
