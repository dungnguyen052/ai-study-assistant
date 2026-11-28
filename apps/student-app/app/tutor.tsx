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
  buildTutorRequest, describeReply, isGroundableDocument, practiceToQuestionInput, TUTOR_DOCUMENT_LIMIT, tutorApi,
  tutorErrorMessage, tutorModes, type TutorMode, type TutorReply, type TutorSource,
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

function TutorWorkspace({ token }: { token: string }) {
  const [enabled, setEnabled] = useState<"checking" | "on" | "off">("checking");
  const [mode, setMode] = useState<TutorMode>("explain");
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
  useEffect(() => { if (sourceKind === "notes" && courses.status === "idle") loadCourses(); }, [sourceKind, courses.status, loadCourses]);
  useEffect(() => { if (sourceKind === "documents" && documents.status === "idle") loadDocuments(); }, [sourceKind, documents.status, loadDocuments]);
  useEffect(() => { if (mode === "practice" && quizzes.status === "idle") loadQuizzes(); }, [mode, quizzes.status, loadQuizzes]);
  useEffect(() => { if (quiz) loadQuestions(); }, [quiz, loadQuestions]);

  function chooseMode(next: TutorMode) {
    setMode(next);
    setError("");
    setReply(null);
    if (next === "practice") setSourceKind("none");
  }

  function toggleDocument(id: string) {
    setDocumentIds((current) => current.includes(id) ? current.filter((item) => item !== id)
      : current.length >= TUTOR_DOCUMENT_LIMIT ? current : [...current, id]);
  }

  async function ask() {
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
            <Text style={{ color: C.ink, fontWeight: "700" }}>1. Chọn bộ câu hỏi</Text>
            {quizzes.status === "loading" && <ActivityIndicator color={C.indigo} />}
            {quizzes.status === "error" && <Text style={{ color: C.danger }}>{quizzes.message}</Text>}
            {quizzes.status === "ready" && (quizzes.items.length ? (
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                {quizzes.items.map((item) => <Chip key={item.id} label={item.title} selected={quiz?.id === item.id}
                  onPress={() => { setQuiz(item); setPracticeQuestion(null); setReply(null); }} disabled={pending} />)}
              </View>
            ) : <Text style={{ color: C.muted }}>Chưa có bộ câu hỏi. Tạo ở mục Luyện tập trước.</Text>)}
            {quiz && <Text style={{ color: C.ink, fontWeight: "700" }}>2. Chọn câu hỏi (cần có lời giải)</Text>}
            {quiz && questions.status === "loading" && <ActivityIndicator color={C.indigo} />}
            {quiz && questions.status === "error" && <Text style={{ color: C.danger }}>{questions.message}</Text>}
            {quiz && questions.status === "ready" && (questions.items.length ? questions.items.map((item) => (
              <Chip key={item.id} label={`${item.prompt}${item.explanation ? "" : "  (chưa có lời giải)"}`} selected={practiceQuestion?.id === item.id}
                onPress={() => { setPracticeQuestion(item); setReply(null); }} disabled={pending || !item.explanation} />
            )) : <Text style={{ color: C.muted }}>Bộ này chưa có câu hỏi.</Text>)}
          </View>
        ) : (
          <>
            <Field placeholder={mode === "correct" ? "Đề bài" : "Câu hỏi của bạn"} value={question} onChangeText={setQuestion} multiline editable={!pending} />
            {mode === "correct" && <Field placeholder="Bài làm của bạn (mỗi bước một dòng)" value={attempt} onChangeText={setAttempt} multiline editable={!pending} />}
            <Text style={{ color: C.ink, fontWeight: "700" }}>Nguồn trả lời</Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              <Chip label="Kiến thức chung" selected={sourceKind === "none"} onPress={() => setSourceKind("none")} disabled={pending} />
              <Chip label="Ghi chú của tôi" selected={sourceKind === "notes"} onPress={() => setSourceKind("notes")} disabled={pending} />
              <Chip label="Tài liệu (DOCX, PPTX)" selected={sourceKind === "documents"} onPress={() => setSourceKind("documents")} disabled={pending} />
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
                <Text style={{ color: C.muted }}>Chọn tối đa {TUTOR_DOCUMENT_LIMIT} tài liệu. PDF chưa được hỗ trợ cho gia sư.</Text>
                {documents.status === "loading" && <ActivityIndicator color={C.indigo} />}
                {documents.status === "error" && <Text style={{ color: C.danger }}>{documents.message}</Text>}
                {documents.status === "ready" && (documents.items.length ? (
                  <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
                    {documents.items.map((document: Document) => <Chip key={document.id} label={document.original_name}
                      selected={documentIds.includes(document.id)} onPress={() => toggleDocument(document.id)} disabled={pending} />)}
                  </View>
                ) : <Text style={{ color: C.muted }}>Chưa có tài liệu DOCX hoặc PPTX nào.</Text>)}
              </View>
            )}
          </>
        )}

        {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
          <Action title={pending ? "Đang hỏi gia sư…" : mode === "practice" ? "Tạo phương án mới" : "Hỏi gia sư"} onPress={ask} disabled={pending} />
          {pending && <Action title="Hủy" secondary onPress={cancel} />}
        </View>
        {pending && <Text style={{ color: C.muted }}>Gia sư đang suy nghĩ, thường mất vài giây.</Text>}
      </Card>
      {reply && <ReplyCard reply={reply} saveState={saveState}
        onSave={mode === "practice" && reply.practice && quiz ? savePractice : undefined} />}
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
