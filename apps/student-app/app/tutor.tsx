import { useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Label, Pill } from "../src/components/ui";
import type { Course, Document } from "../src/lib/api";
import { useAuth } from "../src/lib/auth";
import { courseApi } from "../src/lib/courses";
import { documentApi } from "../src/lib/documents";
import { loadWithTimeout } from "../src/lib/load";
import { practiceApi, practiceErrorMessage, type QuizQuestion, type QuizSet } from "../src/lib/practice";
import {
  buildTutorRequest, describeReply, gradeGeneratedQuiz, isGroundableDocument, practiceToQuestionInput, TUTOR_DOCUMENT_LIMIT, tutorApi,
  tutorErrorMessage, tutorModes, type QuizGenerateReply, type TutorMode, type TutorPractice, type TutorReply, type TutorSource,
} from "../src/lib/tutor";
import { C } from "../src/theme/tokens";

type SourceKind = TutorSource["kind"];
type Loadable<T> = { status: "idle" | "loading" } | { status: "error"; message: string } | { status: "ready"; items: T };

function Chip({ label, selected, onPress, disabled }: { label: string; selected: boolean; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ selected, disabled }} disabled={disabled} onPress={onPress}
      style={{ paddingHorizontal: 14, paddingVertical: 9, borderRadius: 30, borderWidth: 1, borderColor: selected ? C.indigo : C.stroke,
        backgroundColor: selected ? "#E9EDFF" : C.white, opacity: disabled ? 0.5 : 1 }}>
      <Text style={{ color: selected ? C.indigo : C.ink, fontWeight: selected ? "800" : "600", fontSize: 13 }}>{label}</Text>
    </Pressable>
  );
}

function useLoader<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [state, setState] = useState<Loadable<T>>({ status: "idle" });
  const controller = useRef<AbortController | null>(null);
  const run = useCallback(() => {
    controller.current?.abort();
    const current = new AbortController();
    controller.current = current;
    setState({ status: "loading" });
    loadWithTimeout(load, current.signal)
      .then((items) => { if (!current.signal.aborted) setState({ status: "ready", items }); })
      .catch((error) => { if (!current.signal.aborted) setState({ status: "error", message: tutorErrorMessage(error) }); });
  }, [load]);
  useEffect(() => () => controller.current?.abort(), []);
  return [state, run] as const;
}

function ReplyCard({ reply, onSave, saveState }: { reply: TutorReply; onSave?: () => void; saveState: string }) {
  const view = describeReply(reply);
  const tint = view.tone === "answer" ? C.white : view.tone === "warning" ? C.softYellow : C.softPeach;
  const practice = reply.status === "answered" ? reply.practice : null;
  return (
    <Card tint={tint} style={{ gap: 12 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <Label>{view.title}</Label>
        {view.modelLabel && <Pill tint={reply.model === "final" ? C.softMint : C.canvas}>{view.modelLabel}</Pill>}
      </View>
      {!!view.body && !practice && <Text selectable style={{ color: C.ink, fontSize: 15, lineHeight: 24 }}>{view.body}</Text>}
      {reply.citations.map((citation, index) => (
        <View key={`${citation.content_id}-${citation.locator}-${index}`} style={{ gap: 4, padding: 12, borderRadius: 14, backgroundColor: C.paper, borderWidth: 1, borderColor: C.stroke }}>
          <Text style={{ color: C.indigo, fontWeight: "800", fontSize: 12 }}>
            {citation.kind === "note" ? "Ghi chú" : "Tài liệu"} · {citation.title}{citation.locator ? ` · ${citation.locator}` : ""}
          </Text>
          <Text selectable style={{ color: C.ink, lineHeight: 22 }}>“{citation.quote}”</Text>
        </View>
      ))}
      {practice && (
        <View style={{ gap: 8 }}>
          <Text style={{ color: C.ink, fontWeight: "700", lineHeight: 22 }}>{practice.prompt}</Text>
          {practice.options.map((option, index) => (
            <View key={`${index}-${option}`} style={{ flexDirection: "row", gap: 8, padding: 10, borderRadius: 12,
              backgroundColor: index === practice.correct_option_index ? C.softMint : C.paper }}>
              <Text style={{ color: C.ink, fontWeight: "800" }}>{String.fromCharCode(65 + index)}.</Text>
              <Text style={{ color: C.ink, flex: 1 }}>{option}{index === practice.correct_option_index ? "  ✓" : ""}</Text>
            </View>
          ))}
          {!!practice.explanation && <Text style={{ color: C.muted, lineHeight: 21 }}>{practice.explanation}</Text>}
          {onSave && <Action title={saveState === "saving" ? "Đang lưu…" : "Lưu vào bộ câu hỏi"} onPress={onSave} disabled={saveState === "saving" || saveState === "saved"} />}
          {saveState === "saved" && <Text style={{ color: C.indigo, fontWeight: "700" }}>Đã lưu vào bộ câu hỏi.</Text>}
          {saveState.startsWith("error:") && <Text accessibilityRole="alert" style={{ color: C.danger }}>{saveState.slice(6)}</Text>}
        </View>
      )}
    </Card>
  );
}

function GeneratedQuizCard({
  reply,
  canSave,
  saveStates,
  onSaveOne,
  onSaveAll,
}: {
  reply: QuizGenerateReply;
  canSave: boolean;
  saveStates: Record<number, string>;
  onSaveOne: (index: number, item: TutorPractice) => void;
  onSaveAll: () => void;
}) {
  const [selected, setSelected] = useState<Record<number, number>>({});
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    setSelected({});
    setSubmitted(false);
  }, [reply]);

  const modelLabel = reply.model === "final" ? "Gia sư đã huấn luyện" : reply.model === "base" ? "Model gốc" : null;
  if (reply.status !== "generated" || !reply.questions.length) {
    return (
      <Card tint={C.softYellow} style={{ gap: 10 }}>
        <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <Label>Chưa tạo được câu hỏi</Label>
          {modelLabel && <Pill tint={reply.model === "final" ? C.softMint : C.canvas}>{modelLabel}</Pill>}
        </View>
        <Text style={{ color: C.ink, lineHeight: 22 }}>{reply.message || "Chưa tìm thấy đủ nội dung trong học liệu đã chọn."}</Text>
      </Card>
    );
  }

  const grade = gradeGeneratedQuiz(reply.questions, selected);
  const allSaved = reply.questions.every((_, idx) => saveStates[idx] === "saved");
  const anySaving = reply.questions.some((_, idx) => saveStates[idx] === "saving");
  const scoreTint = grade.percent >= 70 ? C.softMint : grade.percent >= 40 ? C.softYellow : "#FDECEC";

  const pickOption = (qIndex: number, optIndex: number) => {
    if (submitted) return;
    setSelected((prev) => ({ ...prev, [qIndex]: optIndex }));
  };

  const retry = () => {
    setSelected({});
    setSubmitted(false);
  };

  return (
    <Card style={{ gap: 14 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <Label>
          {submitted
            ? `Kết quả: ${grade.correct}/${grade.total} câu đúng (${grade.percent}%)`
            : `Bài trắc nghiệm (${reply.questions.length} câu) · Đã chọn ${grade.answered}/${grade.total}`}
        </Label>
        {modelLabel && <Pill tint={reply.model === "final" ? C.softMint : C.canvas}>{modelLabel}</Pill>}
      </View>

      {submitted ? (
        <View style={{ padding: 12, borderRadius: 12, backgroundColor: scoreTint, borderWidth: 1, borderColor: C.stroke, gap: 4 }}>
          <Text style={{ color: C.ink, fontWeight: "800", fontSize: 15 }}>
            Điểm số: {grade.correct}/{grade.total} ({grade.percent}%)
          </Text>
          <Text style={{ color: C.ink, fontSize: 13 }}>
            Đúng: {grade.correct} · Sai: {grade.wrong}{grade.unanswered > 0 ? ` · Chưa chọn: ${grade.unanswered}` : ""}
          </Text>
        </View>
      ) : (
        <Text style={{ color: C.muted, fontSize: 13 }}>
          Chọn đáp án cho từng câu rồi bấm <Text style={{ fontWeight: "700", color: C.ink }}>Nộp bài & Xem kết quả</Text> để chấm điểm và xem giải thích.
        </Text>
      )}

      {reply.questions.map((practice, qIndex) => {
        const state = saveStates[qIndex] ?? "idle";
        const userChoice = selected[qIndex];
        const isAnswered = typeof userChoice === "number";
        const isCorrect = isAnswered && userChoice === practice.correct_option_index;
        return (
          <View key={`${qIndex}-${practice.prompt}`} style={{ gap: 8, padding: 12, borderRadius: 14, backgroundColor: C.paper, borderWidth: 1, borderColor: C.stroke }}>
            <View style={{ flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: 8 }}>
              <Text style={{ color: C.ink, fontWeight: "700", lineHeight: 22, flex: 1 }}>Câu {qIndex + 1}. {practice.prompt}</Text>
              {submitted && (
                <Pill tint={!isAnswered ? C.softYellow : isCorrect ? C.softMint : "#FDECEC"}>
                  {!isAnswered ? "Chưa chọn" : isCorrect ? "✓ Đúng" : "✗ Sai"}
                </Pill>
              )}
            </View>

            {practice.options.map((option, index) => {
              const isPicked = userChoice === index;
              const isRightOption = index === practice.correct_option_index;
              let bg = C.white;
              let border = C.stroke;
              let suffix = "";
              if (!submitted) {
                if (isPicked) {
                  bg = "#E9EDFF";
                  border = C.indigo;
                }
              } else {
                if (isRightOption) {
                  bg = C.softMint;
                  border = "#1F8A5B";
                  suffix = isPicked ? "  ✓ Bạn chọn (Đúng)" : "  ✓ Đáp án đúng";
                } else if (isPicked) {
                  bg = "#FDECEC";
                  border = C.danger;
                  suffix = "  ✗ Bạn chọn";
                }
              }
              return (
                <Pressable
                  key={`${index}-${option}`}
                  accessibilityRole="button"
                  accessibilityState={{ selected: isPicked, disabled: submitted }}
                  disabled={submitted}
                  onPress={() => pickOption(qIndex, index)}
                  style={{
                    flexDirection: "row",
                    gap: 8,
                    padding: 10,
                    borderRadius: 10,
                    backgroundColor: bg,
                    borderWidth: 1.5,
                    borderColor: border,
                  }}
                >
                  <Text style={{ color: !submitted && isPicked ? C.indigo : C.ink, fontWeight: "800" }}>
                    {String.fromCharCode(65 + index)}.
                  </Text>
                  <Text style={{ color: C.ink, flex: 1, fontWeight: isPicked || (submitted && isRightOption) ? "600" : "400" }}>
                    {option}{suffix}
                  </Text>
                </Pressable>
              );
            })}

            {submitted && !!practice.explanation && (
              <View style={{ padding: 10, borderRadius: 10, backgroundColor: C.white, borderWidth: 1, borderColor: C.stroke }}>
                <Text style={{ color: C.ink, fontWeight: "700", fontSize: 12, marginBottom: 2 }}>Giải thích:</Text>
                <Text style={{ color: C.muted, lineHeight: 20 }}>{practice.explanation}</Text>
              </View>
            )}

            {submitted && canSave && (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <Action title={state === "saving" ? "Đang lưu…" : state === "saved" ? "Đã lưu" : "Lưu câu này"} secondary
                  onPress={() => onSaveOne(qIndex, practice)} disabled={state === "saving" || state === "saved"} />
                {state.startsWith("error:") && <Text accessibilityRole="alert" style={{ color: C.danger }}>{state.slice(6)}</Text>}
              </View>
            )}
          </View>
        );
      })}

      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        {!submitted ? (
          <Action
            title={`Nộp bài & Xem kết quả (${grade.answered}/${grade.total})`}
            onPress={() => setSubmitted(true)}
            disabled={grade.answered === 0}
          />
        ) : (
          <Action title="Làm lại bài này" secondary onPress={retry} />
        )}
        {canSave ? (
          <Action
            title={allSaved ? "Đã lưu tất cả" : anySaving ? "Đang lưu…" : "Lưu tất cả vào bộ câu hỏi"}
            secondary={!submitted}
            onPress={onSaveAll}
            disabled={allSaved || anySaving}
          />
        ) : (
          <Text style={{ color: C.muted, fontSize: 12 }}>Chọn bộ câu hỏi ở trên nếu bạn muốn lưu các câu này.</Text>
        )}
      </View>
    </Card>
  );
}

function TutorWorkspace({ token }: { token: string }) {
  const [enabled, setEnabled] = useState<"checking" | "on" | "off">("checking");
  const [mode, setMode] = useState<TutorMode>("explain");
  const [practiceKind, setPracticeKind] = useState<"material" | "existing">("material");
  const [genSource, setGenSource] = useState<"notes" | "documents">("documents");
  const [genTopic, setGenTopic] = useState("");
  const [genCount, setGenCount] = useState<3 | 5 | 10 | 15 | 20>(5);
  const [genReply, setGenReply] = useState<QuizGenerateReply | null>(null);
  const [genSaveStates, setGenSaveStates] = useState<Record<number, string>>({});
  const [recentQuizPrompts, setRecentQuizPrompts] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [attempt, setAttempt] = useState("");
  const [sourceKind, setSourceKind] = useState<SourceKind>("none");
  const [courseId, setCourseId] = useState<string | undefined>();
  const [documentIds, setDocumentIds] = useState<string[]>([]);
  const [quiz, setQuiz] = useState<QuizSet | null>(null);
  const [practiceQuestion, setPracticeQuestion] = useState<QuizQuestion | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [reply, setReply] = useState<TutorReply | null>(null);
  const [saveState, setSaveState] = useState("idle");
  const asking = useRef<AbortController | null>(null);

  const [courses, loadCourses] = useLoader(useCallback((signal: AbortSignal) => courseApi.list(token, signal), [token]));
  const [documents, loadDocuments] = useLoader(useCallback(async (signal: AbortSignal) =>
    (await documentApi.list(token, undefined, signal)).filter(isGroundableDocument), [token]));
  const [quizzes, loadQuizzes] = useLoader(useCallback(async (signal: AbortSignal) =>
    (await practiceApi.listQuizzes(token, { limit: 50 }, signal)).items, [token]));
  const [questions, loadQuestions] = useLoader(useCallback(async (signal: AbortSignal) =>
    quiz ? (await practiceApi.getQuiz(quiz.id, token, signal)).questions : [], [quiz, token]));

  useEffect(() => {
    const controller = new AbortController();
    tutorApi.status(controller.signal).then((on) => setEnabled(on ? "on" : "off")).catch(() => { if (!controller.signal.aborted) setEnabled("off"); });
    return () => { controller.abort(); asking.current?.abort(); };
  }, []);
  useEffect(() => { if ((sourceKind === "notes" || (mode === "practice" && practiceKind === "material" && genSource === "notes")) && courses.status === "idle") loadCourses(); }, [sourceKind, mode, practiceKind, genSource, courses.status, loadCourses]);
  useEffect(() => { if ((sourceKind === "documents" || (mode === "practice" && practiceKind === "material" && genSource === "documents")) && documents.status === "idle") loadDocuments(); }, [sourceKind, mode, practiceKind, genSource, documents.status, loadDocuments]);
  useEffect(() => { if (mode === "practice" && quizzes.status === "idle") loadQuizzes(); }, [mode, quizzes.status, loadQuizzes]);
  useEffect(() => { if (quiz) loadQuestions(); }, [quiz, loadQuestions]);

  function chooseMode(next: TutorMode) {
    setMode(next);
    setError("");
    setReply(null);
    setGenReply(null);
    setGenSaveStates({});
    if (next === "practice") setSourceKind("none");
  }

  function toggleDocument(id: string) {
    setDocumentIds((current) => current.includes(id) ? current.filter((item) => item !== id)
      : current.length >= TUTOR_DOCUMENT_LIMIT ? current : [...current, id]);
  }

  async function ask() {
    if (mode === "practice" && practiceKind === "material") {
      if (genSource === "documents" && !documentIds.length) {
        setError("Chọn ít nhất một tài liệu PDF, DOCX hoặc PPTX.");
        return;
      }
      asking.current?.abort();
      const controller = new AbortController();
      asking.current = controller;
      setPending(true);
      setError("");
      setReply(null);
      setGenReply(null);
      setGenSaveStates({});
      try {
        const body = {
          ...(genSource === "notes" && courseId ? { course_id: courseId } : {}),
          ...(genSource === "documents" ? { document_ids: documentIds } : {}),
          ...(genTopic.trim() ? { topic: genTopic.trim() } : {}),
          count: genCount,
          seed: Math.floor(Math.random() * 2_000_000_000) + 1,
          ...(recentQuizPrompts.length ? { exclude_prompts: recentQuizPrompts.slice(-30) } : {}),
        };
        const generated = await tutorApi.generateQuiz(token, body, controller.signal);
        if (!controller.signal.aborted) {
          setGenReply(generated);
          if (generated.questions.length) {
            setRecentQuizPrompts((prev) => [...prev, ...generated.questions.map((q) => q.prompt)].slice(-40));
          }
        }
      } catch (reason) {
        if (asking.current === controller) setError(tutorErrorMessage(reason));
      } finally {
        if (asking.current === controller) { asking.current = null; setPending(false); }
      }
      return;
    }
    const built = buildTutorRequest({
      mode, question: mode === "practice" ? practiceQuestion?.prompt ?? "" : question, attempt,
      courseId: mode === "practice" ? quiz?.course_id ?? undefined : undefined,
      source: sourceKind === "notes" ? { kind: "notes", courseId } : sourceKind === "documents" ? { kind: "documents", documentIds } : { kind: "none" },
    });
    if ("error" in built) { setError(built.error); return; }
    asking.current?.abort();
    const controller = new AbortController();
    asking.current = controller;
    setPending(true);
    setError("");
    setReply(null);
    setGenReply(null);
    setSaveState("idle");
    try {
      const answer = await tutorApi.answer(token, built.body, controller.signal);
      if (!controller.signal.aborted) setReply(answer);
    } catch (reason) {
      if (asking.current === controller) setError(tutorErrorMessage(reason));
    } finally {
      if (asking.current === controller) { asking.current = null; setPending(false); }
    }
  }

  function cancel() {
    const controller = asking.current;
    asking.current = null;
    controller?.abort();
    setPending(false);
    setError("Đã hủy câu hỏi.");
  }

  async function savePractice() {
    if (!reply?.practice || !quiz || saveState === "saving") return;
    setSaveState("saving");
    try {
      await practiceApi.createQuestion(quiz.id, practiceToQuestionInput(reply.practice), token);
      setSaveState("saved");
    } catch (reason) {
      setSaveState(`error:${practiceErrorMessage(reason)}`);
    }
  }

  async function saveGeneratedOne(index: number, item: TutorPractice) {
    if (!quiz || genSaveStates[index] === "saving" || genSaveStates[index] === "saved") return;
    setGenSaveStates((prev) => ({ ...prev, [index]: "saving" }));
    try {
      await practiceApi.createQuestion(quiz.id, practiceToQuestionInput(item), token);
      setGenSaveStates((prev) => ({ ...prev, [index]: "saved" }));
    } catch (reason) {
      setGenSaveStates((prev) => ({ ...prev, [index]: `error:${practiceErrorMessage(reason)}` }));
    }
  }

  async function saveAllGenerated() {
    if (!quiz || !genReply?.questions.length) return;
    for (let i = 0; i < genReply.questions.length; i += 1) {
      if (genSaveStates[i] !== "saved") {
        await saveGeneratedOne(i, genReply.questions[i]);
      }
    }
  }

  if (enabled === "checking") return <Card style={{ gap: 10, alignItems: "center" }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang kiểm tra gia sư AI…</Text></Card>;
  if (enabled === "off") return (
    <Card tint={C.lavender} style={{ gap: 10, maxWidth: 720 }}>
      <Label>Gia sư AI chưa được bật</Label>
      <Text style={{ color: C.muted, lineHeight: 22 }}>Máy chủ chưa bật AI Tutor (TUTOR_ENABLED) hoặc chưa kết nối được. Các chức năng học tập khác vẫn dùng bình thường.</Text>
      <Action title="Kiểm tra lại" secondary onPress={() => { setEnabled("checking"); tutorApi.status().then((on) => setEnabled(on ? "on" : "off")).catch(() => setEnabled("off")); }} />
    </Card>
  );

  const help = tutorModes.find((item) => item.mode === mode)?.help;
  return (
    <View style={{ gap: 16, maxWidth: 860 }}>
      <Card style={{ gap: 14 }}>
        <Label>Bạn cần gì?</Label>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {tutorModes.map((item) => <Chip key={item.mode} label={item.label} selected={mode === item.mode} onPress={() => chooseMode(item.mode)} disabled={pending} />)}
        </View>
        {!!help && <Text style={{ color: C.muted }}>{help}</Text>}

        {mode === "practice" ? (
          <View style={{ gap: 10 }}>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              <Chip label="Tạo từ Ghi chú / Tài liệu" selected={practiceKind === "material"} onPress={() => { setPracticeKind("material"); setError(""); setReply(null); setGenReply(null); }} disabled={pending} />
              <Chip label="Từ câu hỏi có sẵn" selected={practiceKind === "existing"} onPress={() => { setPracticeKind("existing"); setError(""); setReply(null); setGenReply(null); }} disabled={pending} />
            </View>
            <Text style={{ color: C.ink, fontWeight: "700" }}>1. Chọn bộ câu hỏi {practiceKind === "material" ? "(để lưu câu AI tạo)" : ""}</Text>
            {quizzes.status === "loading" && <ActivityIndicator color={C.indigo} />}
            {quizzes.status === "error" && <Text style={{ color: C.danger }}>{quizzes.message}</Text>}
            {quizzes.status === "ready" && (quizzes.items.length ? (
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                {quizzes.items.map((item) => <Chip key={item.id} label={item.title} selected={quiz?.id === item.id}
                  onPress={() => { setQuiz(item); setPracticeQuestion(null); setReply(null); }} disabled={pending} />)}
              </View>
            ) : <Text style={{ color: C.muted }}>Chưa có bộ câu hỏi. Tạo ở mục Luyện tập trước để lưu kết quả.</Text>)}
            {practiceKind === "existing" ? (
              <>
                {quiz && <Text style={{ color: C.ink, fontWeight: "700" }}>2. Chọn câu hỏi (cần có lời giải)</Text>}
                {quiz && questions.status === "loading" && <ActivityIndicator color={C.indigo} />}
                {quiz && questions.status === "error" && <Text style={{ color: C.danger }}>{questions.message}</Text>}
                {quiz && questions.status === "ready" && (questions.items.length ? questions.items.map((item) => (
                  <Chip key={item.id} label={`${item.prompt}${item.explanation ? "" : "  (chưa có lời giải)"}`} selected={practiceQuestion?.id === item.id}
                    onPress={() => { setPracticeQuestion(item); setReply(null); }} disabled={pending || !item.explanation} />
                )) : <Text style={{ color: C.muted }}>Bộ này chưa có câu hỏi.</Text>)}
              </>
            ) : (
              <View style={{ gap: 10 }}>
                <Text style={{ color: C.ink, fontWeight: "700" }}>2. Chọn nguồn tạo câu hỏi</Text>
                <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                  <Chip label="Tài liệu (PDF, DOCX, PPTX)" selected={genSource === "documents"} onPress={() => setGenSource("documents")} disabled={pending} />
                  <Chip label="Ghi chú của tôi" selected={genSource === "notes"} onPress={() => setGenSource("notes")} disabled={pending} />
                </View>
                {genSource === "notes" && (
                  <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                    <Chip label="Mọi môn" selected={!courseId} onPress={() => setCourseId(undefined)} disabled={pending} />
                    {courses.status === "loading" && <ActivityIndicator color={C.indigo} />}
                    {courses.status === "error" && <Text style={{ color: C.danger }}>{courses.message}</Text>}
                    {courses.status === "ready" && courses.items.map((course: Course) => (
                      <Chip key={course.id} label={course.title} selected={courseId === course.id} onPress={() => setCourseId(course.id)} disabled={pending} />
                    ))}
                  </View>
                )}
                {genSource === "documents" && (
                  <View style={{ gap: 8 }}>
                    <Text style={{ color: C.muted }}>Chọn tối đa {TUTOR_DOCUMENT_LIMIT} tài liệu (PDF, DOCX, PPTX).</Text>
                    {documents.status === "loading" && <ActivityIndicator color={C.indigo} />}
                    {documents.status === "error" && <Text style={{ color: C.danger }}>{documents.message}</Text>}
                    {documents.status === "ready" && (documents.items.length ? (
                      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                        {documents.items.map((document: Document) => <Chip key={document.id} label={document.original_name}
                          selected={documentIds.includes(document.id)} onPress={() => toggleDocument(document.id)} disabled={pending} />)}
                      </View>
                    ) : <Text style={{ color: C.muted }}>Chưa có tài liệu PDF, DOCX hoặc PPTX nào.</Text>)}
                  </View>
                )}
                <Field placeholder="Chủ đề muốn tập trung (không bắt buộc)" value={genTopic} onChangeText={setGenTopic} editable={!pending} />
                <View style={{ flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                  <Text style={{ color: C.ink, fontWeight: "700" }}>Số câu:</Text>
                  {([3, 5, 10, 15, 20] as const).map((n) => (
                    <Chip key={n} label={`${n} câu`} selected={genCount === n} onPress={() => setGenCount(n)} disabled={pending} />
                  ))}
                </View>
              </View>
            )}
          </View>
        ) : (
          <>
            <Field placeholder={mode === "correct" ? "Đề bài" : "Câu hỏi của bạn"} value={question} onChangeText={setQuestion} multiline editable={!pending} />
            {mode === "correct" && <Field placeholder="Bài làm của bạn (mỗi bước một dòng)" value={attempt} onChangeText={setAttempt} multiline editable={!pending} />}
            <Text style={{ color: C.ink, fontWeight: "700" }}>Nguồn trả lời</Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              <Chip label="Kiến thức chung" selected={sourceKind === "none"} onPress={() => setSourceKind("none")} disabled={pending} />
              <Chip label="Ghi chú của tôi" selected={sourceKind === "notes"} onPress={() => setSourceKind("notes")} disabled={pending} />
              <Chip label="Tài liệu (PDF, DOCX, PPTX)" selected={sourceKind === "documents"} onPress={() => setSourceKind("documents")} disabled={pending} />
            </View>
            {sourceKind !== "none" && <Text style={{ color: C.muted, lineHeight: 20 }}>Khi dùng học liệu, gia sư chỉ trích nguyên văn đoạn liên quan để tránh bịa nội dung.</Text>}
            {sourceKind === "notes" && (
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                <Chip label="Mọi môn" selected={!courseId} onPress={() => setCourseId(undefined)} disabled={pending} />
                {courses.status === "loading" && <ActivityIndicator color={C.indigo} />}
                {courses.status === "error" && <Text style={{ color: C.danger }}>{courses.message}</Text>}
                {courses.status === "ready" && courses.items.map((course: Course) => (
                  <Chip key={course.id} label={course.title} selected={courseId === course.id} onPress={() => setCourseId(course.id)} disabled={pending} />
                ))}
              </View>
            )}
            {sourceKind === "documents" && (
              <View style={{ gap: 8 }}>
                <Text style={{ color: C.muted }}>Chọn tối đa {TUTOR_DOCUMENT_LIMIT} tài liệu (PDF, DOCX, PPTX).</Text>
                {documents.status === "loading" && <ActivityIndicator color={C.indigo} />}
                {documents.status === "error" && <Text style={{ color: C.danger }}>{documents.message}</Text>}
                {documents.status === "ready" && (documents.items.length ? (
                  <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                    {documents.items.map((document: Document) => <Chip key={document.id} label={document.original_name}
                      selected={documentIds.includes(document.id)} onPress={() => toggleDocument(document.id)} disabled={pending} />)}
                  </View>
                ) : <Text style={{ color: C.muted }}>Chưa có tài liệu PDF, DOCX hoặc PPTX nào.</Text>)}
              </View>
            )}
          </>
        )}

        {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
          <Action title={pending ? "Đang hỏi gia sư…" : mode === "practice" ? (practiceKind === "material" ? (genReply ? "Tạo bộ câu mới (ngẫu nhiên)" : "Tạo câu hỏi trắc nghiệm") : "Tạo phương án mới") : "Hỏi gia sư"} onPress={ask} disabled={pending} />
          {pending && <Action title="Hủy" secondary onPress={cancel} />}
        </View>
        {pending && <Text style={{ color: C.muted }}>Gia sư đang suy nghĩ, thường mất vài giây.</Text>}
      </Card>
      {reply && <ReplyCard reply={reply} saveState={saveState}
        onSave={mode === "practice" && reply.practice && quiz ? savePractice : undefined} />}
      {genReply && <GeneratedQuizCard reply={genReply} canSave={!!quiz} saveStates={genSaveStates}
        onSaveOne={saveGeneratedOne} onSaveAll={saveAllGenerated} />}
    </View>
  );
}

export default function Tutor() {
  const router = useRouter();
  const { token, demo } = useAuth();
  return (
    <Shell>
      <Heading sub="Hỏi bài, nhờ sửa bài làm hoặc tạo câu luyện tập từ học liệu của chính bạn.">Gia sư AI ✦</Heading>
      {demo || !token ? (
        <Card style={{ gap: 12, maxWidth: 720 }}>
          <Text style={{ color: C.muted }}>Đăng nhập để hỏi gia sư bằng ghi chú, tài liệu và bộ câu hỏi của bạn.</Text>
          <Action title="Đăng nhập / tạo tài khoản" onPress={() => router.push("/sign-in")} />
        </Card>
      ) : <TutorWorkspace key={token} token={token} />}
    </Shell>
  );
}
