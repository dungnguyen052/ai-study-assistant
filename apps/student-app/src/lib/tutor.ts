import { ApiError, request, type Document } from "./api";
import type { QuestionInput } from "./practice";

export type TutorMode = "explain" | "hint" | "correct" | "practice";
export type TutorSource = { kind: "none" } | { kind: "notes"; courseId?: string } | { kind: "documents"; documentIds: string[] };
export type TutorInput = {
  mode: TutorMode;
  question: string;
  attempt?: string;
  source: TutorSource;
  courseId?: string;
};
export type TutorRequestBody = {
  mode: TutorMode;
  question: string;
  student_attempt?: string;
  grounded?: boolean;
  course_id?: string;
  document_ids?: string[];
};
export type Citation = { kind: "note" | "document"; content_id: string; title: string; locator: string; quote: string };
export type TutorPractice = { prompt: string; options: string[]; correct_option_index: number; explanation: string | null };
export type QuizGenerateRequestBody = {
  course_id?: string;
  document_ids?: string[];
  note_ids?: string[];
  topic?: string;
  count?: number;
  seed?: number;
  exclude_prompts?: string[];
};
export type QuizGenerateReply = {
  status: "generated" | "insufficient_evidence";
  model: "base" | "final" | null;
  questions: TutorPractice[];
  message: string;
};
export type TutorReply = {
  mode: TutorMode;
  status: "answered" | "insufficient_evidence" | "needs_verification";
  answer: string;
  model: "base" | "final" | null;
  citations: Citation[];
  practice: TutorPractice | null;
  /** Sửa bài: kết luận đã được bộ kiểm tra bằng code của máy chủ xác nhận. */
  verified?: boolean;
};
export type ReplyView = { tone: "answer" | "warning" | "info"; title: string; body: string; modelLabel: string | null };

export const tutorModes: { mode: TutorMode; label: string; help: string }[] = [
  { mode: "explain", label: "Giải thích", help: "Giải thích từng bước một khái niệm hoặc bài toán." },
  { mode: "hint", label: "Gợi ý", help: "Một gợi ý để bạn tự làm tiếp, không đưa đáp án." },
  { mode: "correct", label: "Sửa bài", help: "Dán bài làm của bạn để tìm bước sai đầu tiên và cách sửa." },
  { mode: "practice", label: "Luyện tập", help: "Chọn một câu trong bộ câu hỏi của bạn để tạo bộ phương án mới." },
];

export const TUTOR_TEXT_LIMIT = 2000;
export const TUTOR_DOCUMENT_LIMIT = 4;
export const TUTOR_TIMEOUT_MS = 100_000;
const groundableExtensions = [".pdf", ".docx", ".pptx"];

export function isGroundableDocument(document: Pick<Document, "original_name">): boolean {
  const name = document.original_name.trim().toLowerCase();
  return groundableExtensions.some((extension) => name.endsWith(extension));
}

/** Kiểm tra và dựng body đúng hợp đồng TutorRequest của backend. Trả { error } khi dữ liệu chưa hợp lệ. */
export function buildTutorRequest(input: TutorInput): { body: TutorRequestBody } | { error: string } {
  const question = input.question.trim();
  const attempt = input.attempt?.trim() ?? "";
  if (!question) return { error: input.mode === "practice" ? "Chọn một câu hỏi trong bộ câu hỏi của bạn." : "Nhập câu hỏi của bạn." };
  if (question.length > TUTOR_TEXT_LIMIT) return { error: `Câu hỏi tối đa ${TUTOR_TEXT_LIMIT} ký tự.` };
  if (attempt.length > TUTOR_TEXT_LIMIT) return { error: `Bài làm tối đa ${TUTOR_TEXT_LIMIT} ký tự.` };
  if (input.mode === "correct" && !attempt) return { error: "Dán bài làm của bạn để gia sư tìm bước sai." };
  const body: TutorRequestBody = { mode: input.mode, question };
  if (input.mode === "correct") body.student_attempt = attempt;
  if (input.mode === "practice") {
    if (input.source.kind !== "none") return { error: "Luyện tập dùng câu hỏi có sẵn, không dùng tài liệu hay ghi chú." };
    if (input.courseId) body.course_id = input.courseId;
    return { body };
  }
  if (input.source.kind === "notes") {
    body.grounded = true;
    if (input.source.courseId) body.course_id = input.source.courseId;
  } else if (input.source.kind === "documents") {
    const ids = [...new Set(input.source.documentIds)];
    if (!ids.length) return { error: "Chọn ít nhất một tài liệu PDF, DOCX hoặc PPTX." };
    if (ids.length > TUTOR_DOCUMENT_LIMIT) return { error: `Chọn tối đa ${TUTOR_DOCUMENT_LIMIT} tài liệu.` };
    body.grounded = true;
    body.document_ids = ids;
  }
  return { body };
}

export function describeReply(reply: TutorReply): ReplyView {
  const modelLabel = reply.model === "final" ? "Gia sư đã huấn luyện" : reply.model === "base" ? "Model gốc" : null;
  if (reply.status === "insufficient_evidence")
    return { tone: "warning", title: "Không đủ dữ kiện trong học liệu", body: "Không tìm thấy đoạn phù hợp trong nguồn bạn chọn. Hãy chọn tài liệu hoặc ghi chú khác, hoặc hỏi cụ thể hơn.", modelLabel };
  if (reply.status === "needs_verification") {
    const body = reply.mode === "practice"
      ? "Câu này cần có đáp án và lời giải trong bộ câu hỏi, và phương án AI tạo phải khớp đáp án. Hãy thêm lời giải cho câu hỏi rồi thử lại."
      : reply.answer;
    return { tone: "info", title: "Chưa thể kiểm chứng", body, modelLabel };
  }
  if (reply.citations.length) {
    const joinedQuotes = reply.citations.map((c) => c.quote).join("\n\n").trim();
    const answerText = reply.answer.trim();
    const body = answerText && answerText !== joinedQuotes ? answerText : "";
    return { tone: "answer", title: body ? "Gia sư trả lời theo học liệu" : "Trích dẫn từ học liệu của bạn", body, modelLabel };
  }
  return { tone: "answer", title: reply.mode === "hint" ? "Gợi ý" : "Gia sư trả lời", body: reply.answer, modelLabel };
}

export function practiceToQuestionInput(practice: TutorPractice): QuestionInput {
  return {
    prompt: practice.prompt,
    options: [...practice.options],
    correct_option_index: practice.correct_option_index,
    explanation: practice.explanation,
  };
}

export type GeneratedQuizGrade = {
  total: number;
  answered: number;
  correct: number;
  wrong: number;
  unanswered: number;
  percent: number;
};

export function gradeGeneratedQuiz(
  questions: TutorPractice[],
  selected: Record<number, number | undefined>,
): GeneratedQuizGrade {
  const total = questions.length;
  let answered = 0;
  let correct = 0;
  let wrong = 0;
  questions.forEach((question, index) => {
    const choice = selected[index];
    if (typeof choice !== "number") return;
    answered += 1;
    if (choice === question.correct_option_index) correct += 1;
    else wrong += 1;
  });
  const unanswered = total - answered;
  const percent = total > 0 ? Math.round((correct / total) * 100) : 0;
  return { total, answered, correct, wrong, unanswered, percent };
}

function errorName(error: unknown): string {
  // fetch bị hủy có thể ném DOMException (không phải lúc nào cũng là Error), nên dựa vào name.
  return typeof error === "object" && error !== null && typeof (error as { name?: unknown }).name === "string"
    ? (error as { name: string }).name : "";
}

export function tutorErrorMessage(error: unknown): string {
  if (errorName(error) === "AbortError") return "Đã hủy câu hỏi.";
  if (errorName(error) === "TimeoutError") return "Gia sư phản hồi quá lâu. Vui lòng thử lại hoặc hỏi ngắn gọn hơn.";
  if (error instanceof ApiError) {
    if (error.status === 401) return "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.";
    if (error.status === 404) return "AI Tutor chưa được bật trên máy chủ, hoặc môn học/tài liệu không còn truy cập được.";
    if (error.status === 422) return "Câu hỏi hoặc lựa chọn nguồn chưa hợp lệ. Vui lòng kiểm tra lại.";
    if (error.status === 503) return "Gia sư chưa thể phản hồi lúc này. Kiểm tra server model rồi thử lại.";
  }
  return error instanceof Error ? error.message : "Không thể hỏi gia sư lúc này. Vui lòng thử lại.";
}

function withTimeout(signal: AbortSignal | undefined, ms: number) {
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, ms);
  const forward = () => controller.abort();
  if (signal?.aborted) controller.abort();
  else signal?.addEventListener("abort", forward);
  return {
    signal: controller.signal,
    timedOut: () => timedOut,
    done: () => { clearTimeout(timer); signal?.removeEventListener("abort", forward); },
  };
}

export const tutorApi = {
  status: async (signal?: AbortSignal) =>
    (await request<{ ai_enabled?: boolean }>("/health", null, { signal })).ai_enabled === true,
  async answer(token: string, body: TutorRequestBody, signal?: AbortSignal, timeoutMs = TUTOR_TIMEOUT_MS): Promise<TutorReply> {
    const limit = withTimeout(signal, timeoutMs);
    try {
      return await request<TutorReply>("/tutor/answer", token, { method: "POST", body: JSON.stringify(body), signal: limit.signal });
    } catch (error) {
      if (limit.timedOut()) {
        const timeout = new Error("Gia sư phản hồi quá lâu.");
        timeout.name = "TimeoutError";
        throw timeout;
      }
      throw error;
    } finally {
      limit.done();
    }
  },
  async generateQuiz(token: string, body: QuizGenerateRequestBody, signal?: AbortSignal, timeoutMs = 240_000): Promise<QuizGenerateReply> {
    const limit = withTimeout(signal, timeoutMs);
    try {
      return await request<QuizGenerateReply>("/tutor/generate-quiz", token, { method: "POST", body: JSON.stringify(body), signal: limit.signal });
    } catch (error) {
      if (limit.timedOut()) {
        const timeout = new Error("Gia sư phản hồi quá lâu.");
        timeout.name = "TimeoutError";
        throw timeout;
      }
      throw error;
    } finally {
      limit.done();
    }
  },
};
