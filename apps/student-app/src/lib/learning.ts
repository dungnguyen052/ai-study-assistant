import { request } from "./api";

export type QuizChoice = { id: string; content: string; is_correct: boolean; position: number };
export type QuizQuestion = { id: string; prompt: string; explanation: string; position: number; choices: QuizChoice[] };
export type Quiz = {
  id: string; title: string; description: string; course_id: string | null; source_type: string;
  question_count: number; created_at: string; updated_at: string; questions?: QuizQuestion[];
};
export type QuizAttempt = {
  id: string; quiz_id: string; course_id: string | null; correct_count: number; total_questions: number;
  score_percent: number; submitted_at: string;
  answers: { question_id: string; selected_choice_id: string | null; is_correct: boolean; prompt: string; selected_answer: string | null; correct_answer: string; explanation: string }[];
};
export type Flashcard = { id: string; front: string; back: string; position: number; remembered: boolean; reviewed_at: string | null };
export type FlashcardDeck = {
  id: string; title: string; description: string; course_id: string | null; source_type: string;
  card_count: number; remembered_count: number; created_at: string; updated_at: string; cards?: Flashcard[];
};
export type LearningProgress = {
  quiz: { attempt_count: number; correct_answers: number; total_answers: number; correct_rate: number; average_score: number; recent_attempts: Omit<QuizAttempt, "answers">[] };
  flashcards: { studied_count: number; remembered_count: number; not_remembered_count: number };
  courses: { course_id: string; title: string; quiz_attempt_count: number; average_quiz_score: number; flashcards_studied: number; flashcards_remembered: number }[];
};
export type DashboardData = {
  counts: { courses: number; notes: number; documents: number; quizzes: number; flashcard_decks: number };
  learning: { quiz_attempt_count: number; average_quiz_score: number; flashcards_studied: number; flashcards_remembered: number };
};

const quizPath = (id: string) => `/quizzes/${encodeURIComponent(id)}`;
const deckPath = (id: string) => `/flashcard-decks/${encodeURIComponent(id)}`;

export const quizApi = {
  list: (token: string, signal?: AbortSignal) => request<Quiz[]>("/quizzes", token, { signal }),
  get: (id: string, token: string) => request<Quiz>(quizPath(id), token),
  create: (input: { title: string; description?: string; course_id?: string | null }, token: string) =>
    request<Quiz>("/quizzes", token, { method: "POST", body: JSON.stringify(input) }),
  update: (id: string, input: { title?: string; description?: string; course_id?: string | null }, token: string) =>
    request<Quiz>(quizPath(id), token, { method: "PATCH", body: JSON.stringify(input) }),
  remove: (id: string, token: string) => request<void>(quizPath(id), token, { method: "DELETE" }),
  addQuestion: (id: string, input: { prompt: string; explanation?: string; choices: { content: string; is_correct: boolean }[] }, token: string) =>
    request<QuizQuestion>(`${quizPath(id)}/questions`, token, { method: "POST", body: JSON.stringify(input) }),
  updateQuestion: (quizId: string, questionId: string, input: { prompt: string; explanation?: string; choices: { content: string; is_correct: boolean }[] }, token: string) =>
    request<QuizQuestion>(`${quizPath(quizId)}/questions/${encodeURIComponent(questionId)}`, token, { method: "PATCH", body: JSON.stringify(input) }),
  removeQuestion: (quizId: string, questionId: string, token: string) =>
    request<void>(`${quizPath(quizId)}/questions/${encodeURIComponent(questionId)}`, token, { method: "DELETE" }),
  submit: (id: string, answers: { question_id: string; choice_id: string }[], token: string) =>
    request<QuizAttempt>(`${quizPath(id)}/attempts`, token, { method: "POST", body: JSON.stringify({ answers }) }),
  attempts: (token: string, quizId?: string) => request<QuizAttempt[]>(`/quiz-attempts${quizId ? `?quiz_id=${encodeURIComponent(quizId)}` : ""}`, token),
};

export const flashcardApi = {
  list: (token: string, signal?: AbortSignal) => request<FlashcardDeck[]>("/flashcard-decks", token, { signal }),
  get: (id: string, token: string) => request<FlashcardDeck>(deckPath(id), token),
  create: (input: { title: string; description?: string; course_id?: string | null }, token: string) =>
    request<FlashcardDeck>("/flashcard-decks", token, { method: "POST", body: JSON.stringify(input) }),
  update: (id: string, input: { title?: string; description?: string; course_id?: string | null }, token: string) =>
    request<FlashcardDeck>(deckPath(id), token, { method: "PATCH", body: JSON.stringify(input) }),
  remove: (id: string, token: string) => request<void>(deckPath(id), token, { method: "DELETE" }),
  addCard: (id: string, input: { front: string; back: string }, token: string) =>
    request<Flashcard>(`${deckPath(id)}/cards`, token, { method: "POST", body: JSON.stringify(input) }),
  updateCard: (deckId: string, cardId: string, input: { front: string; back: string }, token: string) =>
    request<Flashcard>(`${deckPath(deckId)}/cards/${encodeURIComponent(cardId)}`, token, { method: "PATCH", body: JSON.stringify(input) }),
  removeCard: (deckId: string, cardId: string, token: string) =>
    request<void>(`${deckPath(deckId)}/cards/${encodeURIComponent(cardId)}`, token, { method: "DELETE" }),
  setState: (deckId: string, cardId: string, remembered: boolean, token: string) =>
    request<Flashcard>(`${deckPath(deckId)}/cards/${encodeURIComponent(cardId)}/state`, token, { method: "PUT", body: JSON.stringify({ remembered }) }),
};

export const learningApi = {
  progress: (token: string, signal?: AbortSignal) => request<LearningProgress>("/learning/progress", token, { signal }),
  dashboard: (token: string, signal?: AbortSignal) => request<DashboardData>("/dashboard", token, { signal }),
};
