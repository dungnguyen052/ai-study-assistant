import { useCallback, useEffect, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, Modal, Text, View } from "react-native";
import { useAuth } from "../lib/auth";
import { loadWithTimeout } from "../lib/load";
import { practiceApi, practiceErrorMessage, type QuestionInput, type QuizDetail, type QuizQuestion, type QuizSet } from "../lib/practice";
import { C } from "../theme/tokens";
import { PracticeQuestionForm } from "./practice-question-form";
import { Action, Card, Label, Field } from "./ui";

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

  return (
    <View style={{ gap: 14 }}>
      <Action title="← Danh sách bộ câu hỏi" onPress={onClose} secondary disabled={locked || editing} />
      <Card tint={C.softMint} style={{ gap: 10 }}>
        <Label>{displayedQuiz.title}</Label>
        <Text style={{ color: C.muted }}>{displayedQuiz.course_title ?? "Chưa thuộc môn học"} · {displayedQuiz.question_count} câu hỏi</Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
          <Action title="Sửa tên bộ câu hỏi" onPress={() => { setTitleDraft(displayedQuiz.title); setError(""); }} secondary disabled={!editable} />
          <Action title="Xóa bộ câu hỏi" onPress={() => { setDeletion({ kind: "quiz" }); setError(""); }} secondary disabled={!editable} />
          <Action title={starting ? "Đang mở lượt luyện tập…" : "Bắt đầu luyện tập"} onPress={() => onStart(displayedQuiz)} disabled={!editable || displayedQuiz.question_count === 0} />
        </View>
      </Card>
      {titleDraft !== null && (
        <Card style={{ gap: 12 }}>
          <Label>Sửa tên bộ câu hỏi</Label>
          <Field placeholder="Tên bộ câu hỏi" value={titleDraft} onChangeText={setTitleDraft} editable={!locked} />
          {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
            <Action title={busy === "title" ? "Đang lưu…" : "Lưu bộ câu hỏi"} onPress={saveTitle} disabled={locked} />
            <Action title="Hủy" onPress={() => { if (!operation.current) setTitleDraft(null); }} secondary disabled={locked} />
          </View>
        </Card>
      )}
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo }}>{notice}</Text>}
      {loading && <View style={{ flexDirection: "row", gap: 10 }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang tải câu hỏi…</Text></View>}
      {!!loadError && (
        <Card style={{ gap: 10 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
          <Action title="Thử tải lại câu hỏi" onPress={load} secondary />
        </Card>
      )}
      {visibleDetail && (
        <>
          <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
            <Label>Câu hỏi trong bộ</Label>
            <Action title="Thêm câu hỏi" onPress={() => { setQuestionDraft({}); setError(""); }} disabled={!editable || visibleDetail.questions.length >= 100} />
          </View>
          {visibleDetail.questions.length === 0 && <Card><Text style={{ color: C.muted }}>Bộ này chưa có câu hỏi. Thêm câu hỏi để bắt đầu luyện tập.</Text></Card>}
          {visibleDetail.questions.length >= 100 && <Text style={{ color: C.muted }}>Bộ câu hỏi đã đạt giới hạn 100 câu.</Text>}
          {visibleDetail.questions.map((question, index) => (
            <Card key={question.id} style={{ gap: 10 }}>
              <Text style={{ color: C.ink, fontWeight: "800", fontSize: 16 }}>{index + 1}. {question.prompt}</Text>
              {question.options.map((option) => (
                <Text key={option.id} style={{ color: option.id === question.correct_option_id ? C.indigo : C.muted }}>
                  {option.id === question.correct_option_id ? "✓ " : "• "}{option.text}
                </Text>
              ))}
              {question.explanation && <Text style={{ color: C.muted }}>{question.explanation}</Text>}
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
                <Action title={`Sửa câu hỏi ${index + 1}`} onPress={() => { setQuestionDraft({ question }); setError(""); }} secondary disabled={!editable} />
                <Action title={`Xóa câu hỏi ${index + 1}`} onPress={() => { setDeletion({ kind: "question", question }); setError(""); }} secondary disabled={!editable} />
              </View>
            </Card>
          ))}
        </>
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
      <Modal visible={deletion !== null} transparent animationType="fade" onRequestClose={() => { if (!operation.current) setDeletion(null); }}>
        <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
          <Card style={{ width: "100%", maxWidth: 480, gap: 12 }}>
            <Label>{deletion?.kind === "quiz" ? "Xóa bộ câu hỏi này?" : "Xóa câu hỏi này?"}</Label>
            <Text style={{ color: C.ink, fontWeight: "700" }} numberOfLines={3}>{deletion?.kind === "question" ? deletion.question.prompt : displayedQuiz.title}</Text>
            {deletion?.kind === "quiz" && <Text style={{ color: C.muted }}>Các câu hỏi trong bộ sẽ bị xóa. Kết quả đã nộp vẫn còn trong lịch sử.</Text>}
            {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={busy === "delete" ? "Đang xóa…" : deletion?.kind === "quiz" ? "Xác nhận xóa bộ câu hỏi" : "Xác nhận xóa câu hỏi"} onPress={remove} disabled={locked} />
              <Action title="Hủy xóa" onPress={() => { if (!operation.current) setDeletion(null); }} secondary disabled={locked} />
            </View>
          </Card>
        </View>
      </Modal>
    </View>
  );
}
