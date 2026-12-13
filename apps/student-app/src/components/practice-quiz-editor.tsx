import { useCallback, useEffect, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, View, useWindowDimensions } from "react-native";
import { useAuth } from "../lib/auth";
import { loadWithTimeout } from "../lib/load";
import { practiceApi, practiceErrorMessage, type QuestionInput, type QuizDetail, type QuizQuestion, type QuizSet } from "../lib/practice";
import { C } from "../theme/tokens";
import { PracticeQuestionForm } from "./practice-question-form";
import { practiceStyles as s } from "./practice-ui";
import { Action, Card, Label, Field, Heading, Icon, IconButton, Sheet, Text } from "./ui";

type Props = {
  quiz: QuizSet;
  onStart: (quiz: QuizSet) => void;
  starting: boolean;
  onUpdate: (quiz: QuizSet) => void;
  onClose: () => void;
  onDeleted: () => void;
};

type Operation = "title" | "question" | "delete";
type Deletion = { kind: "quiz" } | { kind: "question"; question: QuizQuestion };

export function PracticeQuizEditor({ quiz, onStart, starting, onUpdate, onClose, onDeleted }: Props) {
  const { token } = useAuth();
  const compact = useWindowDimensions().width < 640;
  const { id } = quiz;
  const [detail, setDetail] = useState<QuizDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [titleDraft, setTitleDraft] = useState<string | null>(null);
  const [questionDraft, setQuestionDraft] = useState<{ question?: QuizQuestion } | null>(null);
  const [deletion, setDeletion] = useState<Deletion | null>(null);
  const [busy, setBusy] = useState<Operation | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const pendingLoad = useRef<AbortController | null>(null);
  const operation = useRef<Operation | null>(null);
  const mounted = useRef(false);
  const activeToken = useRef(token);
  activeToken.current = token;
  const latestDetail = useRef(detail);
  latestDetail.current = detail;

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const load = useCallback(() => {
    if (!token) return;
    pendingLoad.current?.abort();
    const controller = new AbortController();
    pendingLoad.current = controller;
    setLoading(true);
    setLoadError("");
    void loadWithTimeout((signal) => practiceApi.getQuiz(id, token, signal), controller.signal)
      .then((loaded) => { if (!controller.signal.aborted) setDetail(loaded); })
      .catch((reason: unknown) => { if (!controller.signal.aborted) setLoadError(practiceErrorMessage(reason)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
  }, [id, token]);

  useFocusEffect(useCallback(() => {
    load();
    return () => pendingLoad.current?.abort();
  }, [load]));

  const locked = starting || busy !== null;
  const editing = titleDraft !== null || questionDraft !== null || deletion !== null;
  const visibleDetail = loading || loadError ? null : detail;
  const editable = visibleDetail !== null && !locked && !editing;
  const displayedQuiz = detail ?? quiz;

  function isCurrent() {
    return mounted.current && activeToken.current === token;
  }

  function sync(next: QuizDetail) {
    const { questions, ...summary } = next;
    setDetail(next);
    onUpdate({ ...summary, question_count: questions.length });
  }

  async function mutate<T>(kind: Operation, request: () => Promise<T>, finish: (result: T) => void) {
    if (!token || starting || operation.current) return;
    operation.current = kind;
    setBusy(kind);
    setError("");
    setNotice("");
    try {
      const result = await request();
      if (!isCurrent()) return;
      pendingLoad.current?.abort();
      setLoading(false);
      setLoadError("");
      finish(result);
    } catch (reason) {
      if (isCurrent()) setError(practiceErrorMessage(reason));
    } finally {
      if (isCurrent()) {
        operation.current = null;
        setBusy(null);
      }
    }
  }

  function saveTitle() {
    if (!token || titleDraft === null || operation.current) return;
    const title = titleDraft.trim();
    if (!title || Array.from(title).length > 160) {
      setError(!title ? "Vui lòng nhập tên bộ câu hỏi." : "Tên bộ câu hỏi không được dài quá 160 ký tự.");
      return;
    }
    void mutate("title", () => practiceApi.updateQuiz(id, { title }, token), (saved) => {
      sync({ ...saved, questions: latestDetail.current?.questions ?? [] });
      setTitleDraft(null);
      setNotice("Đã cập nhật tên bộ câu hỏi.");
    });
  }

  function saveQuestion(input: QuestionInput) {
    if (!token || !questionDraft) return;
    const question = questionDraft.question;
    void mutate("question", () => question ? practiceApi.updateQuestion(id, question.id, input, token) : practiceApi.createQuestion(id, input, token), (saved) => {
      const current = latestDetail.current;
      if (current) {
        const questions = question
          ? current.questions.map((item) => item.id === question.id ? saved : item)
          : [...current.questions, saved];
        sync({ ...current, questions, question_count: questions.length });
      }
      setQuestionDraft(null);
      setNotice(question ? "Đã cập nhật câu hỏi." : "Đã thêm câu hỏi.");
    });
  }

  function remove() {
    if (!token || deletion === null) return;
    if (deletion.kind === "quiz") {
      void mutate("delete", () => practiceApi.removeQuiz(id, token), onDeleted);
      return;
    }
    const questionId = deletion.question.id;
    void mutate("delete", () => practiceApi.removeQuestion(id, questionId, token), () => {
      const current = latestDetail.current;
      if (current) {
        const questions = current.questions.filter((item) => item.id !== questionId);
        sync({ ...current, questions, question_count: questions.length });
      }
      setDeletion(null);
      setNotice("Đã xóa câu hỏi.");
    });
  }

  function closeTitle() {
    if (!operation.current) setTitleDraft(null);
  }
  function closeDelete() {
    if (!operation.current) setDeletion(null);
  }

  return (
    <View style={{ width: "100%", maxWidth: 920 }}>
      <View style={{ alignSelf: "flex-start" }}>
        <Action title="Luyện tập" accessibilityLabel="← Danh sách bộ câu hỏi" icon="chevron-left" compact tone="quiet" onPress={onClose} disabled={locked || editing} />
      </View>
      <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 12 }}>
        <View style={{ flex: 1 }}>
          <Heading sub={`${displayedQuiz.course_title ?? "Chưa thuộc môn học"} · ${displayedQuiz.question_count} câu hỏi`}>{displayedQuiz.title}</Heading>
        </View>
        <Action title={starting ? "Đang mở…" : "Làm bài"} accessibilityLabel={starting ? "Đang mở lượt luyện tập…" : "Bắt đầu luyện tập"}
          icon="play" compact={compact} onPress={() => onStart(displayedQuiz)} disabled={!editable || displayedQuiz.question_count === 0} />
      </View>
      {titleDraft !== null && (
        <Sheet title="Sửa tên bộ câu hỏi" onClose={closeTitle}>
          <Field label="Tên bộ câu hỏi" placeholder="Tên bộ câu hỏi" value={titleDraft} onChangeText={setTitleDraft} editable={!locked} />
          {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
          <View style={s.actions}>
            <Action title={busy === "title" ? "Đang lưu…" : "Lưu bộ câu hỏi"} icon="check" onPress={saveTitle} disabled={locked} />
            <Action title="Hủy" onPress={closeTitle} secondary disabled={locked} />
          </View>
        </Sheet>
      )}
      {loading && <View style={s.row}><ActivityIndicator color={C.indigo} /><Text style={s.muted}>Đang tải câu hỏi…</Text></View>}
      {!!loadError && (
        <Card style={{ gap: 10 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
          <Action title="Thử tải lại câu hỏi" onPress={load} secondary />
        </Card>
      )}
      {visibleDetail && (
        <Card style={{ gap: 16 }}>
          <View style={s.between}>
            <Label>Câu hỏi trong bộ</Label>
            <Action title="Thêm câu" accessibilityLabel="Thêm câu hỏi" icon="plus" tone="quiet" compact
              onPress={() => { setQuestionDraft({}); setError(""); }} disabled={!editable || visibleDetail.questions.length >= 100} />
          </View>
          {!!notice && <Text accessibilityLiveRegion="polite" style={{ ...s.small, color: C.green }}>{notice}</Text>}
          {visibleDetail.questions.length === 0 && <Text style={s.muted}>Bộ này chưa có câu hỏi. Thêm câu hỏi để bắt đầu luyện tập.</Text>}
          {visibleDetail.questions.length >= 100 && <Text style={s.muted}>Bộ câu hỏi đã đạt giới hạn 100 câu.</Text>}
          {visibleDetail.questions.map((question, index) => (
            <View key={question.id} style={{ ...s.inset, padding: compact ? 14 : 18, gap: 10 }}>
              <View style={{ ...s.row, gap: 0 }}>
                <Text style={{ ...s.body, flex: 1 }}>{index + 1}. {question.prompt}</Text>
                <IconButton name="pen-line" label={`Sửa câu hỏi ${index + 1}`} onPress={() => { setQuestionDraft({ question }); setError(""); }} disabled={!editable} />
                <IconButton name="trash-2" label={`Xóa câu hỏi ${index + 1}`} onPress={() => { setDeletion({ kind: "question", question }); setError(""); }} disabled={!editable} />
              </View>
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 14 }}>
                {question.options.map((option) => {
                  const correct = option.id === question.correct_option_id;
                  const color = correct ? C.green : C.muted;
                  return (
                    <View key={option.id} style={{ ...s.row, flexBasis: 280, flexGrow: 1, flexShrink: 1, minHeight: 26 }}>
                      <Icon name={correct ? "circle-check" : "circle"} color={color} size={17} />
                      <Text accessibilityLabel={correct ? `Đáp án đúng: ${option.text}` : option.text}
                        style={{ color, flex: 1, fontWeight: correct ? "700" : "500" }}>{option.text}</Text>
                    </View>
                  );
                })}
              </View>
              {!!question.explanation && (
                <View style={{ ...s.panel, backgroundColor: C.softMint, marginTop: 4 }}>
                  <Text style={{ ...s.small, color: C.green }}>{question.explanation}</Text>
                </View>
              )}
            </View>
          ))}
          <View style={s.between}>
            <Action title="Đổi tên bộ" accessibilityLabel="Sửa tên bộ câu hỏi" icon="pen-line" compact
              onPress={() => { setTitleDraft(displayedQuiz.title); setError(""); }} secondary disabled={!editable} />
            <Action title="Xóa bộ câu hỏi" icon="trash-2" compact tone="danger"
              onPress={() => { setDeletion({ kind: "quiz" }); setError(""); }} disabled={!editable} />
          </View>
        </Card>
      )}
      {questionDraft && (
        <PracticeQuestionForm
          key={questionDraft.question?.id ?? "new"}
          question={questionDraft.question}
          busy={busy === "question"}
          disabled={starting}
          serverError={error}
          onSave={saveQuestion}
          onCancel={() => { if (!operation.current) setQuestionDraft(null); }}
        />
      )}
      {deletion && <Sheet title={deletion.kind === "quiz" ? "Xóa bộ câu hỏi này?" : "Xóa câu hỏi này?"} onClose={closeDelete}>
        <Text style={s.body} numberOfLines={3}>{deletion.kind === "question" ? deletion.question.prompt : displayedQuiz.title}</Text>
        {deletion.kind === "quiz" && <Text style={s.muted}>Các câu hỏi trong bộ sẽ bị xóa. Kết quả đã nộp vẫn còn trong lịch sử.</Text>}
        {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
        <View style={s.actions}>
          <Action title={busy === "delete" ? "Đang xóa…" : deletion.kind === "quiz" ? "Xác nhận xóa bộ câu hỏi" : "Xác nhận xóa câu hỏi"}
            tone="danger" icon="trash-2" onPress={remove} disabled={locked} />
          <Action title="Hủy xóa" onPress={closeDelete} secondary disabled={locked} />
        </View>
      </Sheet>}
    </View>
  );
}
