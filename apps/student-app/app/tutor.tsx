import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Image, Platform, Pressable, View, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { DestinationRow } from "../src/components/quick-panel";
import { Choice, PracticeColumns, ResultSummary, ReviewStatus, StudyBanner, practiceStyles as s } from "../src/components/practice-ui";
import { Action, Card, Field, Heading, Icon, Label, Pill, Sheet, Text } from "../src/components/ui";
import { useAuth } from "../src/lib/auth";
import { courseApi } from "../src/lib/courses";
import { documentApi } from "../src/lib/documents";
import { loadWithTimeout } from "../src/lib/load";
import { practiceApi, practiceErrorMessage, type QuizQuestion, type QuizSet } from "../src/lib/practice";
import {
  buildTutorRequest, describeReply, gradeGeneratedQuiz, isGroundableDocument, practiceToQuestionInput, TUTOR_DOCUMENT_LIMIT, TUTOR_TEXT_LIMIT, tutorApi,
  tutorErrorMessage, tutorModes, type QuizGenerateReply, type TutorMode, type TutorPractice, type TutorReply, type TutorSource,
} from "../src/lib/tutor";
import {
  checkImageContent, explainImage, fetchAiStatus, imageNoteInput, imageTasks, pickImage, validateImageAsset, VISION_IMAGE_LIMIT_MB, visionErrorMessage, type AiStatus, type ImageAsset, type ImageTask, type VisionReply,
} from "../src/lib/vision";
import { noteApi } from "../src/lib/notes";
import { C } from "../src/theme/tokens";

type SourceKind = TutorSource["kind"];
type WorkspaceMode = TutorMode | "image";
type Loadable<T> = { status: "idle" | "loading" } | { status: "error"; message: string } | { status: "ready"; items: T };

function Chip({ label, selected, onPress, disabled, strong, accessibilityLabel }: {
  label: string; selected: boolean; onPress: () => void; disabled?: boolean; strong?: boolean; accessibilityLabel?: string;
}) {
  const { width } = useWindowDimensions();
  const compact = width < 640;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel ?? label} accessibilityState={{ selected, disabled }}
      disabled={disabled} onPress={onPress} style={({ pressed }) => ({
        paddingHorizontal: compact ? (width < 380 ? 8 : 11) : 15, paddingVertical: 8, minHeight: 44,
        maxWidth: "100%", justifyContent: "center", borderRadius: 14, borderWidth: 1,
        borderColor: selected ? C.indigo : C.border, backgroundColor: selected ? strong ? C.indigo : C.softLavender : pressed ? C.mist : C.white,
        opacity: disabled ? 0.6 : 1,
      })}>
      <Text style={{ color: selected ? strong ? C.white : C.deep : C.ink, fontWeight: selected ? "800" : "700", fontSize: compact ? 13 : 14 }}>{label}</Text>
    </Pressable>
  );
}

function SelectRow({ icon, label, detail, selected, onPress, disabled, tint = C.lavender }: {
  icon: string; label: string; detail?: string; selected?: boolean; onPress: () => void; disabled?: boolean; tint?: string;
}) {
  const color = selected ? C.green : C.deep;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityHint={detail}
      disabled={disabled} accessibilityState={{ selected, disabled }} onPress={onPress}
      style={({ pressed }) => ({
        ...s.row, paddingVertical: 12, borderBottomWidth: 1, borderColor: C.stroke,
        backgroundColor: pressed ? C.softLavender : C.white, opacity: disabled ? 0.6 : 1,
      })}>
      <View style={{ width: 42, height: 42, alignItems: "center", justifyContent: "center", borderRadius: 14, backgroundColor: selected ? C.softMint : tint }}>
        <Icon name={icon} size={20} color={color} />
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={s.body}>{label}</Text>
        {!!detail && <Text style={s.small}>{detail}</Text>}
      </View>
      <Icon name={selected ? "check" : "chevron-right"} size={17} color={color} />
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

function ReplyCard({ reply, onSave, saveState, onSource }: { reply: TutorReply; onSource: () => void; onSave?: () => void; saveState: string }) {
  const router = useRouter();
  const view = describeReply(reply);
  const tint = view.tone === "warning" ? C.softYellow : view.tone === "info" ? C.softPeach : reply.mode === "hint" ? C.softMint : C.white;
  const practice = reply.status === "answered" ? reply.practice : null;
  return (
    <Card style={{ gap: 14 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <Label>{view.title}</Label>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6 }}>
          {reply.verified && <Pill tint={C.softMint}>Đã kiểm chứng bằng bộ kiểm tra</Pill>}
          {view.modelLabel && <Pill tint={reply.model === "final" ? C.softMint : C.canvas}>{view.modelLabel}</Pill>}
        </View>
      </View>
      {!!view.body && !practice && (
        <View style={tint === C.white ? undefined : { ...s.panel, backgroundColor: tint }}>
          <Text selectable style={{ color: C.ink, fontSize: 15, lineHeight: 24 }}>{view.body}</Text>
          {reply.status === "insufficient_evidence" && <Action title="Chọn nguồn khác" icon="arrow-right" compact tone="quiet" onPress={onSource} />}
        </View>
      )}
      {reply.citations.map((citation, index) => (
        <View key={`${citation.content_id}-${citation.locator}-${index}`} style={{ ...s.panel, backgroundColor: C.softLavender, borderTopLeftRadius: 0, borderBottomLeftRadius: 0, borderLeftWidth: 4, borderLeftColor: C.indigo, alignItems: "flex-start" }}>
          <Text style={s.small}>
            {citation.kind === "note" ? "Ghi chú" : "Tài liệu"} · {citation.title}{citation.locator ? ` · ${citation.locator}` : ""}
          </Text>
          <Text selectable style={s.body}>“{citation.quote}”</Text>
          <Action title={citation.kind === "note" ? "Mở ghi chú" : "Mở tài liệu"} tone="quiet" compact icon="arrow-up-right"
            onPress={() => router.push({ pathname: citation.kind === "note" ? "/notes" : "/documents", params: { open_id: citation.content_id } })} />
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

function ImageReplyCard({ reply, noteState, onSaveNote, onOpenNote, onAskTutor }: {
  reply: VisionReply; noteState: string; onSaveNote: () => void; onOpenNote?: () => void; onAskTutor?: () => void;
}) {
  const title = reply.mode === "explain" ? "Giải thích hình ảnh" : "Chữ đọc được từ ảnh";
  const saved = noteState.startsWith("saved:");
  return (
    <Card style={{ gap: 14 }}>
      <Label>{title}</Label>
      <Text selectable style={{ color: C.ink, fontSize: 15, lineHeight: 24 }}>{reply.answer}</Text>
      <Text style={s.small}>AI có thể đọc nhầm chữ viết tay hoặc công thức. Hãy đối chiếu với ảnh gốc.</Text>
      <View style={s.actions}>
        <Action title={saved ? "Đã lưu ghi chú" : noteState === "saving" ? "Đang lưu…" : "Lưu thành ghi chú"} icon={saved ? "check" : "notebook-pen"}
          compact secondary onPress={onSaveNote} disabled={saved || noteState === "saving"} />
        {saved && onOpenNote && <Action title="Mở ghi chú" icon="arrow-up-right" compact tone="quiet" onPress={onOpenNote} />}
        {saved && onAskTutor && <Action title="Hỏi tiếp từ ghi chú" icon="sparkles" compact tone="quiet" onPress={onAskTutor} />}
      </View>
      {saved && <Text style={s.small}>Ghi chú đã vào mục Ghi chú và có thể làm học liệu cho Gia sư AI, tạo trắc nghiệm hoặc tìm kiếm.</Text>}
      {noteState.startsWith("error:") && <Text accessibilityRole="alert" style={{ color: C.danger }}>{noteState.slice(6)}</Text>}
    </Card>
  );
}

function GeneratedQuizCard({
  reply,
  destination,
  onSelectDestination,
  saveStates,
  onSaveOne,
  onSaveAll,
}: {
  reply: QuizGenerateReply;
  destination: QuizSet | null;
  onSelectDestination: () => void;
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

  const retry = () => {
    setSelected({});
    setSubmitted(false);
  };

  const saveAll = destination && (
    <Action title={allSaved ? "Đã lưu tất cả" : anySaving ? "Đang lưu…" : `Lưu ${grade.total} câu vào bộ`}
      accessibilityLabel={allSaved ? "Đã lưu tất cả" : anySaving ? "Đang lưu…" : "Lưu tất cả vào bộ câu hỏi"}
      icon={allSaved ? "check" : "bookmark"} compact secondary={!submitted} onPress={onSaveAll}
      disabled={allSaved || anySaving} />
  );
  const target = (
    <View style={s.between}>
      {destination && <Text style={{ ...s.small, flexShrink: 1 }}>Bộ nhận câu hỏi · {destination.title}</Text>}
      <Action title={destination ? "Đổi bộ" : "Chọn bộ để lưu"} icon="layers" tone="quiet" compact onPress={onSelectDestination} disabled={anySaving} />
    </View>
  );

  return (
    <View style={{ gap: 16 }}>
      {submitted ? (
        <ResultSummary kind="Làm thử với AI" title={`Điểm số: ${grade.correct}/${grade.total} (${grade.percent}%)`}
          correct={grade.correct} total={grade.total} score={grade.percent}>
          <Text style={s.small}>Đúng: {grade.correct} · Sai: {grade.wrong}{grade.unanswered > 0 ? ` · Chưa chọn: ${grade.unanswered}` : ""}</Text>
          <Text style={{ ...s.small, color: C.ink }}>Điểm bài thử không tính vào Tiến độ. Lưu câu hỏi để luyện tập sau.</Text>
          {target}
          <View style={s.actions}>
            {saveAll}
            <Action title="Làm lại bài này" icon="refresh-cw" secondary compact onPress={retry} />
          </View>
        </ResultSummary>
      ) : (
        <Card style={{ gap: 14 }}>
          <View style={s.between}>
            <Pill tint={C.lavender}>Làm thử với AI</Pill>
            {modelLabel && <Pill tint={C.canvas}>{modelLabel}</Pill>}
          </View>
          <Text style={s.body} accessibilityLiveRegion="polite">Bài trắc nghiệm ({reply.questions.length} câu) · Đã chọn {grade.answered}/{grade.total}</Text>
          <View style={s.progress}>
            <View style={{ backgroundColor: C.indigo, width: `${100 * grade.answered / grade.total}%`, height: 8, borderRadius: 8 }} />
          </View>
          <View style={{ ...s.panel, backgroundColor: C.softYellow }}>
            <Text style={{ ...s.small, color: C.ink }}>Bài làm thử không tính vào Tiến độ. Chọn đáp án rồi nộp bài để xem lời giải.</Text>
          </View>
          {!!reply.message && <Text style={s.small}>{reply.message}</Text>}
        </Card>
      )}
      {submitted && <View style={s.between}><Label>Xem lại từng câu</Label><Pill tint={C.canvas}>{grade.total} câu</Pill></View>}
      {reply.questions.map((practice, qIndex) => {
        const state = saveStates[qIndex] ?? "idle";
        const userChoice = selected[qIndex];
        const isAnswered = typeof userChoice === "number";
        const isCorrect = isAnswered && userChoice === practice.correct_option_index;
        return (
          <Card key={`${qIndex}-${practice.prompt}`} style={{ gap: 14 }}>
            <View style={s.row}>
              <Text style={{ ...s.body, flex: 1 }}>Câu {qIndex + 1}. {practice.prompt}</Text>
              {submitted && <ReviewStatus ai correct={isCorrect} blank={!isAnswered} />}
            </View>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
              {practice.options.map((option, index) => (
                <Choice key={index} role="button" index={index} text={option} selected={userChoice === index}
                  disabled={submitted} correct={submitted ? index === practice.correct_option_index : undefined}
                  onPress={() => setSelected((prev) => ({ ...prev, [qIndex]: index }))} />
              ))}
            </View>
            {submitted && !!practice.explanation && (
              <View style={{ gap: 5 }}>
                <Text style={{ ...s.small, fontWeight: "800", color: C.green }}>Giải thích</Text>
                <Text style={s.muted}>{practice.explanation}</Text>
              </View>
            )}
            {submitted && destination && (
              <View style={{ alignItems: "center", gap: 8 }}>
                <Action title={state === "saving" ? "Đang lưu…" : state === "saved" ? "Đã lưu" : "Lưu câu này"}
                  icon={state === "saved" ? "check" : "bookmark"} tone="quiet" compact
                  onPress={() => onSaveOne(qIndex, practice)} disabled={anySaving || state === "saved"} />
                {state.startsWith("error:") && <Text accessibilityRole="alert" style={{ color: C.danger }}>{state.slice(6)}</Text>}
              </View>
            )}
          </Card>
        );
      })}
      {!submitted && (
        <Card style={{ gap: 10 }}>
          {target}
          <View style={s.actions}>
            <Action icon="check" title={`Nộp bài & Xem kết quả (${grade.answered}/${grade.total})`}
              onPress={() => setSubmitted(true)} disabled={grade.answered === 0} />
            {saveAll}
          </View>
        </Card>
      )}
    </View>
  );
}

type TutorProps = { token: string; practice: boolean; documentId?: string; noteCourseId?: string; startImage?: boolean; imageCourse?: string };

function TutorWorkspace({ token, practice, documentId, noteCourseId, startImage, imageCourse }: TutorProps) {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const compact = width < 640;
  const [picker, setPicker] = useState<"source" | "quiz" | "imageCourse" | null>(null);
  const [connectionError, setConnectionError] = useState(false);
  const [resolvingLink, setResolvingLink] = useState(Boolean(documentId || noteCourseId));
  const [enabled, setEnabled] = useState<"checking" | "on" | "off">("checking");
  const [ai, setAi] = useState<AiStatus>({ tutor: false, vision: false });
  const [mode, setMode] = useState<WorkspaceMode>(practice ? "practice" : "explain");
  const [image, setImage] = useState<ImageAsset | null>(null);
  const [imageTask, setImageTask] = useState<ImageTask>("explain");
  const [imageQuestion, setImageQuestion] = useState("");
  const [imageCourseId, setImageCourseId] = useState<string | undefined>(imageCourse);
  // Ghi chú Gemini chép từ ảnh, để Gia sư đã huấn luyện tạo trắc nghiệm đúng từ ghi chú đó.
  const [genNoteIds, setGenNoteIds] = useState<string[]>([]);
  // Lời nhắc khi Gemini đã đọc ảnh xong và chuyển văn bản sang Gia sư nội bộ.
  const [handoff, setHandoff] = useState("");
  const [imageReply, setImageReply] = useState<VisionReply | null>(null);
  const [imageAskedWith, setImageAskedWith] = useState<{ question: string; courseId?: string }>({ question: "" });
  const [noteState, setNoteState] = useState("idle");
  const [practiceKind, setPracticeKind] = useState<"material" | "existing">("material");
  const [genSource, setGenSource] = useState<"notes" | "documents">(noteCourseId && !documentId ? "notes" : "documents");
  const [genTopic, setGenTopic] = useState("");
  const [genCount, setGenCount] = useState<3 | 5 | 10 | 15 | 20>(5);
  const [genReply, setGenReply] = useState<QuizGenerateReply | null>(null);
  const [genSaveStates, setGenSaveStates] = useState<Record<number, string>>({});
  const [recentQuizPrompts, setRecentQuizPrompts] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [attempt, setAttempt] = useState("");
  const [sourceKind, setSourceKind] = useState<SourceKind>(documentId ? "documents" : noteCourseId ? "notes" : "none");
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

  const applyStatus = useCallback((status: AiStatus) => {
    setAi(status);
    // Chỉ có đọc ảnh (chưa bật Tutor nội bộ): mở thẳng chế độ ảnh.
    if (status.vision && (startImage || !status.tutor)) setMode("image");
    setEnabled(status.tutor || status.vision ? "on" : "off");
  }, [startImage]);
  useEffect(() => {
    const controller = new AbortController();
    fetchAiStatus(controller.signal).then((status) => { if (!controller.signal.aborted) applyStatus(status); })
      .catch(() => { if (!controller.signal.aborted) { setConnectionError(true); setEnabled("off"); } });
    return () => { controller.abort(); asking.current?.abort(); };
  }, [applyStatus]);
  const material = mode === "practice" && practiceKind === "material";
  const source = material ? genSource : sourceKind;
  const saving = saveState === "saving" || Object.values(genSaveStates).includes("saving");
  const locked = pending || saving;

  useEffect(() => {
    if (enabled !== "on" || !ai.tutor) return;
    if ((source === "notes" || noteCourseId || source === "documents") && courses.status === "idle") loadCourses();
    if ((source === "documents" || documentId) && documents.status === "idle") loadDocuments();
  }, [source, noteCourseId, documentId, enabled, courses.status, documents.status, loadCourses, loadDocuments]);

  // Never send a deep-linked question as general knowledge while its
  // source is loading, missing, or inaccessible to the signed-in student.
  const linkedList = documentId ? documents : courses;
  const waiting = linkedList.status === "idle" || linkedList.status === "loading";
  const needsSource = resolvingLink && mode !== "image" && (mode !== "practice" || material);
  useEffect(() => {
    if (!resolvingLink || linkedList.status !== "ready") return;
    const id = documentId || noteCourseId;
    if (!id || !linkedList.items.some(item => item.id === id)) return;
    if (documentId) setDocumentIds([id]);
    else setCourseId(id);
    setResolvingLink(false);
  }, [linkedList, resolvingLink, documentId, noteCourseId]);

  useEffect(() => { if (enabled === "on" && ai.tutor && mode === "practice" && quizzes.status === "idle") loadQuizzes(); }, [enabled, ai.tutor, mode, quizzes.status, loadQuizzes]);
  // Đọc ảnh dùng môn học làm ngữ cảnh và lưu trắc nghiệm vào bộ câu hỏi có sẵn.
  useEffect(() => {
    if (enabled === "on" && mode === "image" && courses.status === "idle") loadCourses();
  }, [enabled, mode, courses.status, loadCourses]);
  useEffect(() => { if (quiz) loadQuestions(); }, [quiz, loadQuestions]);

  function chooseMode(next: WorkspaceMode) {
    if (mode === next) return;
    setMode(next);
    setError("");
    setReply(null);
    setImageReply(null);
    setGenReply(null);
    setGenSaveStates({});
    setHandoff("");
  }

  async function chooseImage(from: "library" | "camera") {
    if (locked) return;
    setError("");
    try {
      const picked = await pickImage(from);
      if (picked.kind === "denied") { setError("Chưa có quyền dùng camera. Hãy bật quyền trong Cài đặt của thiết bị."); return; }
      if (picked.kind === "canceled") return;
      const invalid = validateImageAsset(picked.asset) ?? await checkImageContent(picked.asset);
      // Ảnh không hợp lệ thì bỏ luôn ảnh cũ, để nút gửi không dùng nhầm ảnh trước đó.
      setImageReply(null);
      if (invalid) { setImage(null); setError(invalid); return; }
      setImage(picked.asset);
      setImageQuestion(""); // câu hỏi của ảnh trước không áp dụng cho ảnh mới
    } catch (reason) {
      setError(visionErrorMessage(reason));
    }
  }

  function chooseImageTask(next: ImageTask) {
    if (next === imageTask) return;
    setImageTask(next);
    setError("");
    setImageReply(null);
    setGenReply(null);
    setGenSaveStates({});
  }

  async function askImage() {
    if (!image) { setError("Chọn hoặc chụp một ảnh trước."); return; }
    asking.current?.abort();
    const controller = new AbortController();
    asking.current = controller;
    setPending(true);
    setError("");
    setImageReply(null);
    setGenReply(null);
    setGenSaveStates({});
    setNoteState("idle");
    let stage: "vision" | "tutor" = "vision";
    const topic = imageQuestion.trim();
    try {
      if (imageTask === "explain" || imageTask === "transcribe") {
        const answer = await explainImage(token, image, { mode: imageTask, question: imageQuestion, courseId: imageCourseId }, controller.signal);
        if (!controller.signal.aborted) {
          setImageReply(answer);
          setImageAskedWith({ question: imageQuestion, courseId: imageCourseId });
        }
      } else if (imageTask === "correct") {
        // Gemini chỉ chép đề và bài làm; Gia sư đã huấn luyện chấm ngay sau đó.
        const read = await explainImage(token, image, { mode: "transcribe_work", question: imageQuestion, courseId: imageCourseId }, controller.signal);
        if (controller.signal.aborted) return;
        const problem = Array.from((read.problem ?? "").trim()).slice(0, TUTOR_TEXT_LIMIT).join("");
        const work = Array.from((read.attempt ?? "").trim()).slice(0, TUTOR_TEXT_LIMIT).join("");
        if (!work && problem) {
          // Ảnh chỉ có đề, chưa có bài làm: chưa có gì để chấm, nên Gia sư giải thích cách làm.
          chooseMode("explain");
          setSourceKind("none");
          setResolvingLink(false);
          setQuestion(problem);
          setHandoff("Ảnh chỉ có đề bài, chưa có bài làm nên chưa chấm được. Gia sư đã huấn luyện hướng dẫn cách làm bên dưới; làm xong, chụp lại để được chấm.");
          stage = "tutor";
          const explained = await tutorApi.answer(token, { mode: "explain", question: problem, grounded: false }, controller.signal);
          if (!controller.signal.aborted) setReply(explained);
          return;
        }
        chooseMode("correct");
        setSourceKind("none");
        setResolvingLink(false);
        setQuestion(problem);
        setAttempt(work);
        setSaveState("idle");
        const built = buildTutorRequest({ mode: "correct", question: problem, attempt: work, source: { kind: "none" } });
        if ("error" in built) {
          setHandoff(`Gemini đã chép ảnh nhưng chưa tách được đủ đề bài và bài làm. Điền phần còn thiếu rồi bấm "Hỏi gia sư".`);
          return;
        }
        setHandoff("Gemini đã chép đề và bài làm từ ảnh. Gia sư đã huấn luyện đang chấm…");
        stage = "tutor";
        const graded = await tutorApi.answer(token, built.body, controller.signal);
        if (controller.signal.aborted) return;
        setReply(graded);
        setHandoff(`Gemini chép đề và bài làm từ ảnh, Gia sư đã huấn luyện chấm bên dưới. Nếu chữ bị đọc nhầm (nhất là chữ viết tay), sửa trong ô Đề bài hoặc Bài làm rồi bấm "Hỏi gia sư" để chấm lại.`);
      } else {
        // Trắc nghiệm: Gemini chép ảnh thành ghi chú, Gia sư đã huấn luyện tạo câu hỏi từ đúng ghi chú đó.
        const read = await explainImage(token, image, { mode: "transcribe", question: imageQuestion, courseId: imageCourseId }, controller.signal);
        if (controller.signal.aborted) return;
        stage = "tutor";
        const note = await noteApi.create(imageNoteInput(read, { question: topic, courseId: imageCourseId }), token);
        if (controller.signal.aborted) return;
        chooseMode("practice");
        choosePracticeKind("material");
        setGenSource("notes");
        setCourseId(imageCourseId);
        setGenNoteIds([note.id]);
        setGenTopic(topic);
        setResolvingLink(false);
        const generated = await tutorApi.generateQuiz(token, {
          note_ids: [note.id],
          ...(imageCourseId ? { course_id: imageCourseId } : {}),
          ...(topic ? { topic } : {}),
          count: genCount,
          seed: Math.floor(Math.random() * 2_000_000_000) + 1,
        }, controller.signal);
        if (!controller.signal.aborted) {
          setGenReply(generated);
          if (generated.questions.length) setRecentQuizPrompts((prev) => [...prev, ...generated.questions.map((q) => q.prompt)].slice(-40));
        }
      }
    } catch (reason) {
      if (asking.current === controller) setError(stage === "tutor" ? tutorErrorMessage(reason) : visionErrorMessage(reason));
    } finally {
      if (asking.current === controller) { asking.current = null; setPending(false); }
    }
  }

  async function saveImageNote() {
    if (!imageReply || noteState === "saving" || noteState.startsWith("saved:")) return;
    setNoteState("saving");
    try {
      const note = await noteApi.create(imageNoteInput(imageReply, imageAskedWith), token);
      setNoteState(`saved:${note.id}`);
    } catch (reason) {
      setNoteState(`error:${reason instanceof Error ? reason.message : "Không lưu được ghi chú. Vui lòng thử lại."}`);
    }
  }

  function askTutorFromNote() {
    // Ghi chú vừa lưu nằm trong môn đã chọn: chuyển sang Gia sư nội bộ, nguồn là ghi chú của môn đó.
    chooseMode("explain");
    setSourceKind("notes");
    setCourseId(imageAskedWith.courseId);
    setResolvingLink(false);
    setQuestion(imageAskedWith.question);
  }

  function toggleDocument(id: string) {
    setResolvingLink(false);
    setDocumentIds((current) => current.includes(id) ? current.filter((item) => item !== id)
      : current.length >= TUTOR_DOCUMENT_LIMIT ? current : [...current, id]);
  }

  async function ask() {
    if (needsSource || locked) return;
    if (mode === "image") { await askImage(); return; }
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
          ...(genSource === "notes" && genNoteIds.length ? { note_ids: genNoteIds } : {}),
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
      source: mode === "practice" ? { kind: "none" } : sourceKind === "notes" ? { kind: "notes", courseId } : sourceKind === "documents" ? { kind: "documents", documentIds } : { kind: "none" },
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

  if (enabled === "checking") return (
    <Card style={{ gap: 10, alignItems: "center" }}>
      <ActivityIndicator color={C.indigo} />
      <Text accessibilityLiveRegion="polite" style={s.muted}>Đang kiểm tra gia sư AI…</Text>
    </Card>
  );
  if (enabled === "off") return (
    <PracticeColumns aside={
      <Card style={{ gap: 7 }}>
        <Label>Tiếp tục học</Label>
        <DestinationRow item={{ icon: "folder-open", label: "Đọc tài liệu", detail: "Mở lại tệp đã lưu", path: "/documents" }} navigate={path => router.push(path)} />
        <DestinationRow item={{ icon: "notebook-pen", label: "Viết ghi chú", detail: "Ghi lại câu cần hỏi", path: { pathname: "/notes", params: { compose: "1" } } }} navigate={path => router.push(path)} />
        <DestinationRow item={{ icon: "history", label: "Xem lại bài làm", detail: "Tìm câu sai để ôn lại", path: { pathname: "/practice", params: { history: "1" } } }} navigate={path => router.push(path)} />
      </Card>
    }>
    <Card style={{ gap: 14 }}>
      <StudyBanner title={connectionError ? "Chưa kết nối được" : "Gia sư AI chưa được bật"} resting
        description={connectionError ? "Kiểm tra kết nối rồi thử lại." : "Bạn vẫn có thể đọc tài liệu và làm bài đã lưu."} />
      <View style={s.actions}>
        <Action title="Mở Luyện tập" icon="list-checks" compact onPress={() => router.push("/practice")} />
        <Action title="Kiểm tra lại" icon="refresh-cw" secondary compact onPress={() => {
          setEnabled("checking");
          setConnectionError(false);
          fetchAiStatus().then(applyStatus).catch(() => { setConnectionError(true); setEnabled("off"); });
        }} />
      </View>
    </Card>
    </PracticeColumns>
  );

  function showSources() {
    setPicker("source");
  }

  function chooseSource(kind: SourceKind) {
    if (kind !== source) setResolvingLink(false);
    setError("");
    setGenNoteIds([]);
    if (material && kind !== "none") setGenSource(kind);
    else setSourceKind(kind);
  }

  function choosePracticeKind(next: "material" | "existing") {
    if (practiceKind === next) return;
    setPracticeKind(next);
    setError("");
    setReply(null);
    setGenReply(null);
  }

  function chooseQuiz(next: QuizSet) {
    if (next.id !== quiz?.id) {
      setQuiz(next);
      setPracticeQuestion(null);
      setReply(null);
      setGenSaveStates({});
    }
    setPicker(null);
  }

  const courseName = (id: string | null | undefined) => courses.status === "ready" ? courses.items.find((item) => item.id === id)?.title : undefined;
  const selectedDocs = documents.status === "ready" ? documents.items.filter((item) => documentIds.includes(item.id)) : [];
  const existing = mode === "practice" && !material;
  const tabs = { ...s.actions, gap: compact ? 5 : 8 };
  const currentImageTask = imageTasks.find((item) => item.task === imageTask) ?? imageTasks[0];
  const imageCourseName = imageCourseId ? courseName(imageCourseId) ?? "Môn đã chọn" : "Không chọn môn";
  const actionTitle = mode === "image" ? currentImageTask.action
    : material ? genReply ? "Tạo bộ câu mới (ngẫu nhiên)" : "Tạo câu hỏi trắc nghiệm" : existing ? "Tạo phương án mới" : "Hỏi gia sư";
  const suggested = mode === "practice" ? material ? "Chọn nguồn và số câu. Bạn có thể lưu vào bộ sau khi làm bài."
    : "Chọn câu đã có lời giải để tạo phương án mới." : tutorModes.find((item) => item.mode === mode)?.help;
  const selectedSource = needsSource ? (waiting ? "Đang kiểm tra nguồn…" : "Chưa thể chọn học liệu")
    : source === "notes" && material && genNoteIds.length ? "Ghi chú chép từ ảnh"
    : source === "notes" ? courseName(courseId) ?? "Mọi môn"
    : source === "documents" ? selectedDocs.map((doc) => doc.original_name).join(", ") || "Chọn tài liệu"
    : "Kiến thức chung";
  const sourceDetail = needsSource ? (waiting ? "Đang tải danh sách của bạn." : "Không tìm thấy nguồn hoặc chưa tải được. Hãy chọn lại.")
    : source === "notes" ? "Ghi chú của tôi" : source === "documents"
    ? selectedDocs.length === 1 ? courseName(selectedDocs[0].course_id) ?? "Tài liệu của tôi" : "PDF, DOCX hoặc PPTX"
    : "Không dùng học liệu";
  const sourcePicker = (
    <View style={{ gap: 7 }}>
      <View style={s.between}>
        <Text style={s.body}>Nguồn trả lời</Text>
        <Action title="Thay đổi" icon="chevron-down" compact tone="quiet" onPress={showSources} disabled={locked} />
      </View>
      <Pressable accessibilityRole="button" accessibilityLabel={`Đổi nguồn: ${selectedSource}`} disabled={locked}
        style={({ pressed }) => [s.inset, s.row, pressed && { backgroundColor: C.softLavender }]} onPress={showSources}>
        <View style={{ backgroundColor: source === "notes" ? C.softYellow : C.lavender, width: 42, height: 42, justifyContent: "center", alignItems: "center", borderRadius: 14 }}>
          <Icon name={source === "notes" ? "notebook-pen" : source === "documents" ? "file-text" : "globe"} size={21} color={C.deep} />
        </View>
        <View style={{ flex: 1, gap: 2 }}>
          <Text style={s.body}>{selectedSource}</Text>
          <Text style={s.small}>{sourceDetail}</Text>
        </View>
      </Pressable>
    </View>
  );

  return (
    <PracticeColumns aside={<>
      <StudyBanner title="Học cùng Mây" description="Chọn học liệu để đối chiếu câu trả lời với nguồn của bạn." />
      <Card style={{ gap: 4 }}>
        <Label>Bạn cần gì?</Label>
        {ai.tutor && <>
          <SelectRow icon="file-text" label="Giải thích từ học liệu" detail="Chọn tài liệu hoặc ghi chú" tint={C.softMint} disabled={locked}
            onPress={() => { chooseMode("explain"); showSources(); }} />
          <SelectRow icon="calculator" label="Kiểm tra lời giải" detail="Tìm bước sai đầu tiên" tint={C.softPeach} disabled={locked}
            onPress={() => chooseMode("correct")} />
          <SelectRow icon="list-checks" label="Tạo 3 câu trắc nghiệm" detail="Luyện tập từ học liệu" disabled={locked}
            onPress={() => { chooseMode("practice"); choosePracticeKind("material"); setGenCount(3); showSources(); }} />
        </>}
        {ai.vision && <SelectRow icon="camera" label="Đọc ảnh bài tập" detail="Chụp đề, bài làm hoặc biểu đồ" tint={C.softYellow} disabled={locked}
          onPress={() => chooseMode("image")} />}
      </Card>
    </>}>
      <Card style={{ gap: compact ? 13 : 16 }}>
        {!!handoff && mode !== "image" && (
          <View style={{ ...s.panel, backgroundColor: C.softYellow, flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
            <Icon name="camera" size={18} color={C.deep} />
            <Text accessibilityLiveRegion="polite" style={{ ...s.small, color: C.ink, flex: 1 }}>{handoff}</Text>
          </View>
        )}
        <View style={tabs} accessibilityLabel="Bạn cần gì?">
          {ai.tutor && tutorModes.map((item) => (
            <Chip key={item.mode} label={item.label} selected={mode === item.mode} strong
              onPress={() => chooseMode(item.mode)} disabled={locked} />
          ))}
          {ai.vision && <Chip label="Đọc ảnh" accessibilityLabel="Đọc và giải thích ảnh" selected={mode === "image"} strong
            onPress={() => chooseMode("image")} disabled={locked} />}
        </View>
        {mode === "image" ? (
          <>
            <View style={tabs}>
              {imageTasks.filter((item) => ai.tutor || !item.tutor).map((item) => (
                <Chip key={item.task} label={item.label} accessibilityLabel={`Ảnh: ${item.label}`} selected={imageTask === item.task}
                  onPress={() => chooseImageTask(item.task)} disabled={locked} />
              ))}
            </View>
            <Text style={s.small}>{currentImageTask.help}</Text>
            {!ai.tutor && <Text style={s.small}>Sửa bài và tạo trắc nghiệm từ ảnh cần bật Gia sư AI đã huấn luyện trên máy chủ.</Text>}
            {image ? (
              <View style={{ gap: 8 }}>
                <Image source={{ uri: image.uri }} resizeMode="contain" accessibilityLabel="Ảnh đã chọn"
                  style={{ width: "100%", height: compact ? 220 : 300, borderRadius: 14, backgroundColor: C.canvas }} />
                <View style={s.actions}>
                  <Action title="Đổi ảnh" icon="image" secondary compact onPress={() => chooseImage("library")} disabled={locked} />
                  {Platform.OS !== "web" && <Action title="Chụp lại" icon="camera" secondary compact onPress={() => chooseImage("camera")} disabled={locked} />}
                  <Action title="Bỏ ảnh" icon="x" tone="quiet" compact onPress={() => { setImage(null); setImageReply(null); }} disabled={locked} />
                </View>
              </View>
            ) : (
              <View style={{ ...s.panel, backgroundColor: C.softLavender, gap: 10 }}>
                <Text style={s.body}>Chọn ảnh đề bài, bài làm viết tay, công thức, biểu đồ hoặc slide.</Text>
                <View style={s.actions}>
                  <Action title="Chọn ảnh" icon="image" compact onPress={() => chooseImage("library")} disabled={locked} />
                  {Platform.OS !== "web" && <Action title="Chụp ảnh" icon="camera" secondary compact onPress={() => chooseImage("camera")} disabled={locked} />}
                </View>
                <Text style={s.small}>{`JPG, PNG, WebP hoặc HEIC, tối đa ${VISION_IMAGE_LIMIT_MB} MB.`}</Text>
              </View>
            )}
            <Field label={currentImageTask.field} placeholder={imageTask === "quiz" ? "Ví dụ: định nghĩa đạo hàm" : "Ví dụ: giải câu 2, hoặc giải thích trục tung của biểu đồ"}
              value={imageQuestion} onChangeText={setImageQuestion} multiline editable={!locked} style={{ minHeight: 72 }} />
            <View style={s.between}>
              <View style={{ flex: 1, gap: 2 }}>
                <Text style={s.body}>Môn học</Text>
                <Text style={s.small}>Giúp gia sư dùng đúng thuật ngữ; ghi chú lưu vào môn này.</Text>
              </View>
              <Action title={imageCourseName} icon="book-open" secondary compact onPress={() => setPicker("imageCourse")} disabled={locked} />
            </View>
            {imageTask === "quiz" && <View style={s.between}>
              <Text style={s.body}>Số câu</Text>
              <View style={tabs}>
                {([3, 5, 10] as const).map((n) => (
                  <Chip key={n} label={`${n} câu`} selected={genCount === n} onPress={() => setGenCount(n)} disabled={locked} />
                ))}
              </View>
            </View>}
            <View style={{ flexDirection: "row", gap: 8, alignItems: "flex-start" }}>
              <Icon name="shield-check" size={17} color={C.muted} />
              <Text style={{ ...s.small, flex: 1 }}>Ảnh được gửi tới Google Gemini để xử lý và không được lưu trên máy chủ của ứng dụng. Tránh gửi ảnh có thông tin cá nhân.</Text>
            </View>
          </>
        ) : mode === "practice" ? (
          <>
            <View style={tabs}>
              <Chip label="Từ học liệu" accessibilityLabel="Tạo từ Ghi chú / Tài liệu" selected={material}
                onPress={() => choosePracticeKind("material")} disabled={locked} />
              <Chip label="Câu có sẵn" accessibilityLabel="Từ câu hỏi có sẵn" selected={existing}
                onPress={() => choosePracticeKind("existing")} disabled={locked} />
            </View>
            <Text style={s.small}>{suggested}</Text>
            {material && <>
              {sourcePicker}
              <Field label="Chủ đề muốn tập trung" placeholder="Chủ đề muốn tập trung (không bắt buộc)" value={genTopic} onChangeText={setGenTopic} editable={!locked} />
              <View style={s.between}>
                <Text style={s.body}>Số câu</Text>
                <View style={tabs}>
                  {([3, 5, 10, 15, 20] as const).map((n) => (
                    <Chip key={n} label={`${n} câu`} selected={genCount === n} onPress={() => setGenCount(n)} disabled={locked} />
                  ))}
                </View>
              </View>
            </>}
            <View style={s.between}>
              <Text style={s.body}>{material ? "Lưu vào bộ (tùy chọn)" : "Bộ câu hỏi"}</Text>
              <Action title={quiz?.title ?? "Chọn bộ câu hỏi"} icon="layers" secondary compact onPress={() => setPicker("quiz")} disabled={locked} />
            </View>
            {existing && quiz && (
              <View style={{ gap: 5 }}>
                {questions.status === "loading" && <ActivityIndicator color={C.indigo} />}
                {questions.status === "error" && <Text accessibilityRole="alert" style={{ color: C.danger }}>{questions.message}</Text>}
                {questions.status === "ready" && (questions.items.length ? questions.items.map((item) => (
                  <SelectRow key={item.id} icon="list-checks" label={item.prompt} detail={item.explanation ? undefined : "Chưa có lời giải"}
                    selected={practiceQuestion?.id === item.id} onPress={() => { setPracticeQuestion(item); setReply(null); }}
                    disabled={locked || !item.explanation} />
                )) : <Text style={s.muted}>Bộ này chưa có câu hỏi.</Text>)}
              </View>
            )}
          </>
        ) : (
          <>
            <Field label={mode === "correct" ? "Đề bài" : "Câu hỏi của bạn"} placeholder={mode === "correct" ? "Đề bài" : "Câu hỏi của bạn"}
              value={question} onChangeText={setQuestion} multiline editable={!locked} style={{ minHeight: mode === "correct" ? 80 : 102 }} />
            {mode === "correct" && <Field label="Bài làm của bạn" placeholder="Bài làm của bạn (mỗi bước một dòng)" value={attempt}
              onChangeText={setAttempt} multiline editable={!locked} style={{ minHeight: 92 }} />}
            {mode !== "explain" && <Text style={s.small}>{suggested}</Text>}
            {sourcePicker}
          </>
        )}
        {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
        <View style={s.actions}>
          <Action title={pending ? mode === "image" ? "Gemini đang đọc ảnh…" : "Đang hỏi gia sư…" : actionTitle} icon="sparkles" compact={compact}
            onPress={ask} disabled={locked || needsSource || (mode === "image" && !image)} />
          {pending && <Action title="Hủy" secondary onPress={cancel} />}
        </View>
        {pending && <View style={s.row}>
          <ActivityIndicator color={C.indigo} />
          <Text accessibilityLiveRegion="polite" style={{ ...s.small, flex: 1 }}>
            {mode === "image" ? "Đang gửi ảnh tới Gemini. Thường mất vài giây đến nửa phút." : material ? `Đang tạo ${genCount} câu hỏi. Quá trình này có thể mất vài phút.` : "Đang xử lý câu hỏi. Bạn có thể hủy nếu không muốn chờ."}
          </Text>
        </View>}
      </Card>
      {mode === "image" && imageReply && <ImageReplyCard reply={imageReply} noteState={noteState} onSaveNote={saveImageNote}
        onOpenNote={() => router.push({ pathname: "/notes", params: { open_id: noteState.slice(6) } })}
        onAskTutor={ai.tutor ? askTutorFromNote : undefined} />}
      {reply && <ReplyCard reply={reply} saveState={saveState} onSource={showSources}
        onSave={mode === "practice" && reply.practice && quiz ? savePractice : undefined} />}
      {genReply && <GeneratedQuizCard reply={genReply} destination={quiz} onSelectDestination={() => setPicker("quiz")}
        saveStates={genSaveStates} onSaveOne={saveGeneratedOne} onSaveAll={saveAllGenerated} />}
      {picker === "source" && (
        <Sheet title="Nguồn học liệu" onClose={() => setPicker(null)}>
          <View style={tabs}>
            <Chip label="Tài liệu" accessibilityLabel="Tài liệu (PDF, DOCX, PPTX)" selected={source === "documents"} onPress={() => chooseSource("documents")} />
            <Chip label="Ghi chú" accessibilityLabel="Ghi chú của tôi" selected={source === "notes"} onPress={() => chooseSource("notes")} />
            {!material && <Chip label="Kiến thức chung" selected={source === "none"} onPress={() => chooseSource("none")} />}
          </View>
          {source === "none" && <Text style={s.muted}>Gia sư sẽ trả lời dựa trên kiến thức chung.</Text>}
          {source === "notes" && (
            <View>
              <SelectRow icon="notebook-pen" label="Mọi môn" selected={!needsSource && !courseId} onPress={() => { setResolvingLink(false); setGenNoteIds([]); setCourseId(undefined); }} />
              {courses.status === "loading" && <ActivityIndicator color={C.indigo} />}
              {courses.status === "error" && <>
                <Text accessibilityRole="alert" style={{ color: C.danger }}>{courses.message}</Text>
                <Action title="Thử tải lại môn học" secondary onPress={loadCourses} />
              </>}
              {courses.status === "ready" && courses.items.map((course) => (
                <SelectRow key={course.id} icon="notebook-pen" label={course.title} selected={course.id === courseId} onPress={() => { setResolvingLink(false); setGenNoteIds([]); setCourseId(course.id); }} />
              ))}
            </View>
          )}
          {source === "documents" && (
            <View>
              <Text style={s.small}>Đã chọn {documentIds.length}/{TUTOR_DOCUMENT_LIMIT} tài liệu. Chọn PDF có lớp chữ, DOCX hoặc PPTX.</Text>
              {documents.status === "loading" && <ActivityIndicator color={C.indigo} />}
              {documents.status === "error" && <>
                <Text accessibilityRole="alert" style={{ color: C.danger }}>{documents.message}</Text>
                <Action title="Thử tải lại tài liệu" secondary onPress={loadDocuments} />
              </>}
              {documents.status === "ready" && (documents.items.length ? documents.items.map((doc) => (
                <SelectRow key={doc.id} icon="file-text" label={doc.original_name} detail={courseName(doc.course_id)}
                  selected={documentIds.includes(doc.id)} disabled={!documentIds.includes(doc.id) && documentIds.length >= TUTOR_DOCUMENT_LIMIT}
                  onPress={() => toggleDocument(doc.id)} />
              )) : <Text style={s.muted}>Chưa có tài liệu PDF, DOCX hoặc PPTX nào.</Text>)}
            </View>
          )}
          <Action title="Xong" icon="check" onPress={() => setPicker(null)} />
        </Sheet>
      )}
      {picker === "imageCourse" && (
        <Sheet title="Môn học của ảnh" onClose={() => setPicker(null)}>
          <SelectRow icon="globe" label="Không chọn môn" detail="Ghi chú sẽ để độc lập" selected={!imageCourseId}
            onPress={() => { setImageCourseId(undefined); setPicker(null); }} />
          {courses.status === "loading" && <ActivityIndicator color={C.indigo} />}
          {courses.status === "error" && <>
            <Text accessibilityRole="alert" style={{ color: C.danger }}>{courses.message}</Text>
            <Action title="Thử tải lại môn học" secondary onPress={loadCourses} />
          </>}
          {courses.status === "ready" && courses.items.map((course) => (
            <SelectRow key={course.id} icon="book-open" label={course.title} detail={course.subject} selected={course.id === imageCourseId}
              onPress={() => { setImageCourseId(course.id); setPicker(null); }} />
          ))}
        </Sheet>
      )}
      {picker === "quiz" && (
        <Sheet title={material ? "Chọn bộ để lưu câu hỏi" : "Chọn bộ câu hỏi"} onClose={() => setPicker(null)}>
          {quizzes.status === "loading" && <ActivityIndicator color={C.indigo} />}
          {quizzes.status === "error" && <>
            <Text accessibilityRole="alert" style={{ color: C.danger }}>{quizzes.message}</Text>
            <Action title="Thử tải lại bộ câu hỏi" secondary onPress={loadQuizzes} />
          </>}
          {quizzes.status === "ready" && (quizzes.items.length ? (
            <View>
              {quizzes.items.map((item) => <SelectRow key={item.id} icon="layers" label={item.title}
                detail={item.course_title ?? "Chưa thuộc môn học"} selected={item.id === quiz?.id} onPress={() => chooseQuiz(item)} />)}
            </View>
          ) : <Text style={s.muted}>Chưa có bộ câu hỏi. Tạo ở mục Luyện tập trước để lưu câu hỏi.</Text>)}
          <Action title="Mở Luyện tập" icon="list-checks" secondary onPress={() => { setPicker(null); router.push("/practice"); }} />
          <Action title="Làm mới danh sách" icon="refresh-cw" tone="quiet" onPress={loadQuizzes} disabled={quizzes.status === "loading"} />
        </Sheet>
      )}
    </PracticeColumns>
  );
}

export default function Tutor() {
  const router = useRouter();
  const { token, demo } = useAuth();
  const params = useLocalSearchParams<{ document_id?: string; course_id?: string; mode?: string }>();
  const documentId = typeof params.document_id === "string" ? params.document_id : undefined;
  const noteCourseId = typeof params.course_id === "string" ? params.course_id : undefined;
  const practice = params.mode === "practice";
  const startImage = params.mode === "image";
  return (
    <Shell>
      <Heading sub="Hiểu bài từ chính học liệu của bạn.">Gia sư AI</Heading>
      {demo || !token ? (
        <Card style={{ gap: 12, maxWidth: 720 }}>
          <Text style={s.muted}>Đăng nhập để hỏi gia sư bằng ghi chú, tài liệu và bộ câu hỏi của bạn.</Text>
          <Action title="Đăng nhập / tạo tài khoản" onPress={() => router.push("/sign-in")} />
        </Card>
      ) : (
        <TutorWorkspace key={JSON.stringify([token, documentId, noteCourseId, practice, startImage])}
          token={token} practice={practice} documentId={documentId}
          noteCourseId={startImage ? undefined : noteCourseId} startImage={startImage} imageCourse={startImage ? noteCourseId : undefined} />
      )}
    </Shell>
  );
}
