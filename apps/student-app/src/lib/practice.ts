import { ApiError, request } from "./api";

export type QuizSet = {
  id: string;
  title: string;
  course_id: string | null;
  course_title: string | null;
  question_count: number;
  created_at: string;
  updated_at: string;
};

export type PracticeOption = { id: string; text: string };
export type PracticeQuestion = { id: string; prompt: string; options: PracticeOption[] };
export type QuizQuestion = PracticeQuestion & { correct_option_id: string; explanation: string | null };
export type QuizDetail = QuizSet & { questions: QuizQuestion[] };
export type QuestionInput = { prompt: string; options: string[]; correct_option_index: number; explanation?: string | null };
type QuizInput = { title: string; course_id: string };
type Page<T> = { items: T[]; has_more: boolean };
type PageFilter = { limit?: number; offset?: number };

type AttemptInfo = {
  id: string;
  source_attempt_id: string | null;
  quiz_title: string;
  course_id: string | null;
  course_title: string | null;
  started_at: string;
};

export type StartedAttempt = AttemptInfo & { quiz_id: string | null; questions: PracticeQuestion[] };
export type PracticeSummary = AttemptInfo & {
  quiz_id: string | null;
  submitted_at: string;
  correct_count: number;
  question_count: number;
  blank_count: number;
  score: number;
};
export type PracticeResult = PracticeSummary & {
  questions: (QuizQuestion & { selected_option_id: string | null; is_correct: boolean })[];
};
export type PracticeTotals = {
  attempt_count: number;
  original_count: number;
  review_count: number;
  correct_count: number;
  question_count: number;
  accuracy: number | null;
};
export type CourseProgress = PracticeTotals & {
  course_id: string | null;
  course_title: string | null;
  course_exists: boolean;
  latest_submitted_at: string;
};
export type PracticeProgress = PracticeTotals & {
  latest_attempt: PracticeSummary | null;
  recent_attempts: PracticeSummary[];
  courses: CourseProgress[];
  has_more_courses: boolean;
};
type ProgressFilter = { recentLimit?: number; courseLimit?: number; courseOffset?: number };
export type PracticeAnswer = { question_id: string; option_id: string | null };
type Selections = Readonly<Partial<Record<string, string>>>;

function pageQuery({ courseId, limit, offset }: PageFilter & { courseId?: string }) {
  const query = new URLSearchParams();
  if (courseId !== undefined) query.set("course_id", courseId);
  if (limit !== undefined) query.set("limit", String(limit));
  if (offset !== undefined) query.set("offset", String(offset));
  const search = query.toString();
  return search ? `?${search}` : "";
}

function questionBody(input: QuestionInput) {
  return JSON.stringify({
    prompt: input.prompt.trim(),
    options: input.options.map((option) => option.trim()),
    correct_option_index: input.correct_option_index,
    explanation: input.explanation?.trim() || null,
  });
}

const quizzesPath = "/practice/quizzes";
const attemptsPath = "/practice/attempts";
const quizPath = (id: string) => `${quizzesPath}/${encodeURIComponent(id)}`;
const questionPath = (quizId: string, id: string) => `${quizPath(quizId)}/questions/${encodeURIComponent(id)}`;
const attemptPath = (id: string) => `${attemptsPath}/${encodeURIComponent(id)}`;

export const practiceApi = {
  listQuizzes: (token: string, filter: PageFilter & { courseId?: string } = {}, signal?: AbortSignal) =>
    request<Page<QuizSet>>(`${quizzesPath}${pageQuery(filter)}`, token, { signal }),
  getQuiz: (id: string, token: string, signal?: AbortSignal) =>
    request<QuizDetail>(quizPath(id), token, { signal }),
  createQuiz: ({ title, course_id }: QuizInput, token: string) =>
    request<QuizSet>(quizzesPath, token, { method: "POST", body: JSON.stringify({ title: title.trim(), course_id }) }),
  updateQuiz: (id: string, { title, course_id }: Partial<QuizInput>, token: string) =>
    request<QuizSet>(quizPath(id), token, { method: "PATCH", body: JSON.stringify({ title: title?.trim(), course_id }) }),
  removeQuiz: (id: string, token: string) =>
    request<void>(quizPath(id), token, { method: "DELETE" }),
  createQuestion: (quizId: string, input: QuestionInput, token: string) =>
    request<QuizQuestion>(`${quizPath(quizId)}/questions`, token, { method: "POST", body: questionBody(input) }),
  updateQuestion: (quizId: string, id: string, input: QuestionInput, token: string) =>
    request<QuizQuestion>(questionPath(quizId, id), token, { method: "PATCH", body: questionBody(input) }),
  removeQuestion: (quizId: string, id: string, token: string) =>
    request<void>(questionPath(quizId, id), token, { method: "DELETE" }),
  start: (quizId: string, token: string, signal?: AbortSignal) =>
    request<StartedAttempt>(`${quizPath(quizId)}/attempts`, token, { method: "POST", signal }),
  review: (id: string, token: string, signal?: AbortSignal) =>
    request<StartedAttempt>(`${attemptPath(id)}/review`, token, { method: "POST", signal }),
  submit: (id: string, answers: readonly PracticeAnswer[], token: string, signal?: AbortSignal) =>
    request<PracticeResult>(`${attemptPath(id)}/submit`, token, { method: "POST", body: JSON.stringify({ answers }), signal }),
  abandon: (id: string, token: string, signal?: AbortSignal) =>
    request<void>(attemptPath(id), token, { method: "DELETE", signal }),
  listAttempts: (token: string, filter: PageFilter = {}, signal?: AbortSignal) =>
    request<Page<PracticeSummary>>(`${attemptsPath}${pageQuery(filter)}`, token, { signal }),
  getAttempt: (id: string, token: string, signal?: AbortSignal) =>
    request<PracticeResult>(attemptPath(id), token, { signal }),
  getProgress(token: string, filter: ProgressFilter = {}, signal?: AbortSignal) {
    const query = new URLSearchParams();
    if (filter.recentLimit !== undefined) query.set("recent_limit", String(filter.recentLimit));
    if (filter.courseLimit !== undefined) query.set("course_limit", String(filter.courseLimit));
    if (filter.courseOffset !== undefined) query.set("course_offset", String(filter.courseOffset));
    const search = query.toString();
    return request<PracticeProgress>(`/progress${search ? `?${search}` : ""}`, token, { signal });
  },
};

export function practiceErrorMessage(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 403 || error.status === 404) return "Không tìm thấy bộ câu hỏi, môn học hoặc lượt làm.";
    if (error.status === 422) return "Thông tin câu hỏi hoặc đáp án chưa hợp lệ. Vui lòng kiểm tra lại.";
  }
  return error instanceof Error ? error.message : "Không thể hoàn tất thao tác. Vui lòng thử lại.";
}

export function validateQuestionInput(input: QuestionInput) {
  const prompt = input.prompt.trim();
  const options = input.options.map((option) => option.trim().normalize("NFC"));
  if (!prompt) return "Vui lòng nhập nội dung câu hỏi.";
  if (Array.from(prompt).length > 2_000) return "Nội dung câu hỏi tối đa 2.000 ký tự.";
  if (options.length < 2 || options.length > 6) return "Câu hỏi cần từ 2 đến 6 phương án.";
  if (options.some((option) => !option)) return "Vui lòng nhập đầy đủ các phương án.";
  if (options.some((option) => Array.from(option).length > 500)) return "Mỗi phương án tối đa 500 ký tự.";
  if (new Set(options.map((option) => option.toLowerCase())).size !== options.length) return "Các phương án không được trùng nhau.";
  if (!Number.isInteger(input.correct_option_index) || input.correct_option_index < 0 || input.correct_option_index >= options.length) {
    return "Vui lòng chọn một đáp án đúng.";
  }
  if (Array.from(input.explanation?.trim() ?? "").length > 3_000) return "Lời giải tối đa 3.000 ký tự.";
  return null;
}

export type PracticeRun = { index: number; selections: Selections; submission: PracticeAnswer[] | null };
export type RunAction = { type: "go"; index: number }
  | { type: "select"; optionId: string }
  | { type: "submit"; answers: PracticeAnswer[] };

export function updatePracticeRun(run: PracticeRun, action: RunAction, questions: readonly PracticeQuestion[]): PracticeRun {
  if (action.type === "go") {
    return { ...run, index: Math.max(0, Math.min(action.index, questions.length - 1)) };
  }
  if (run.submission) return run;
  if (action.type === "submit") return { ...run, submission: action.answers };

  const question = questions[run.index];
  if (!question?.options.some(({ id }) => id === action.optionId)) return run;
  return { ...run, selections: { ...run.selections, [question.id]: action.optionId } };
}

export function buildPracticeAnswers(questions: readonly PracticeQuestion[], selections: Selections) {
  return questions.map((question): PracticeAnswer => ({ question_id: question.id, option_id: selections[question.id] ?? null }));
}
