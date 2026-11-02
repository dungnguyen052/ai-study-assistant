import { useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Label, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";
import { courseApi } from "../src/lib/courses";
import type { Course } from "../src/lib/api";
import { quizApi, type Quiz, type QuizAttempt, type QuizQuestion } from "../src/lib/learning";

const emptyChoices = () => ["", ""];

export default function Practice() {
  const { token, demo } = useAuth();
  const [quizzes, setQuizzes] = useState<Quiz[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [active, setActive] = useState<Quiz | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [courseId, setCourseId] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [explanation, setExplanation] = useState("");
  const [choices, setChoices] = useState(emptyChoices);
  const [correct, setCorrect] = useState(0);
  const [editingQuestion, setEditingQuestion] = useState<QuizQuestion | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [result, setResult] = useState<QuizAttempt | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load(signal?: AbortSignal) {
    if (!token) return;
    try {
      const [quizList, courseList] = await Promise.all([quizApi.list(token, signal), courseApi.list(token, signal)]);
      setQuizzes(quizList); setCourses(courseList);
    } catch (err) { if ((err as Error).name !== "AbortError") setError((err as Error).message); }
  }
  useEffect(() => {
    const controller = new AbortController();
    setQuizzes([]); setCourses([]); setActive(null); setResult(null); setError("");
    if (!demo && token) void load(controller.signal);
    return () => controller.abort();
  }, [demo, token]);

  async function openQuiz(quiz: Quiz) {
    if (!token) return;
    setBusy(true); setError(""); setResult(null); setAnswers({}); setTitle(""); setDescription(""); setCourseId(null);
    try { setActive(await quizApi.get(quiz.id, token)); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  async function saveQuiz() {
    if (!token || !title.trim()) return;
    setBusy(true); setError("");
    try {
      if (active && title) await quizApi.update(active.id, { title: title.trim(), description, course_id: courseId }, token);
      else await quizApi.create({ title: title.trim(), description, course_id: courseId }, token);
      setTitle(""); setDescription(""); setCourseId(null); setActive(null); await load();
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  function editQuiz(quiz: Quiz) {
    setActive(quiz); setTitle(quiz.title); setDescription(quiz.description); setCourseId(quiz.course_id); setResult(null);
  }
  async function removeQuiz(quiz: Quiz) {
    if (!token) return;
    setBusy(true); setError("");
    try { await quizApi.remove(quiz.id, token); if (active?.id === quiz.id) setActive(null); await load(); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  function resetQuestionForm() {
    setPrompt(""); setExplanation(""); setChoices(emptyChoices()); setCorrect(0); setEditingQuestion(null);
  }
  function editQuestion(question: QuizQuestion) {
    setEditingQuestion(question); setPrompt(question.prompt); setExplanation(question.explanation);
    setChoices(question.choices.map((choice) => choice.content));
    setCorrect(Math.max(0, question.choices.findIndex((choice) => choice.is_correct)));
  }
  async function saveQuestion() {
    if (!token || !active || !prompt.trim() || choices.length < 2 || choices.some((choice) => !choice.trim())) return;
    setBusy(true); setError("");
    const input = { prompt: prompt.trim(), explanation, choices: choices.map((content, index) => ({ content: content.trim(), is_correct: index === correct })) };
    try {
      if (editingQuestion) await quizApi.updateQuestion(active.id, editingQuestion.id, input, token);
      else await quizApi.addQuestion(active.id, input, token);
      resetQuestionForm(); setActive(await quizApi.get(active.id, token)); await load();
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  async function removeQuestion(question: QuizQuestion) {
    if (!token || !active) return;
    setBusy(true);
    try { await quizApi.removeQuestion(active.id, question.id, token); setActive(await quizApi.get(active.id, token)); await load(); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  async function submit() {
    if (!token || !active) return;
    setBusy(true); setError("");
    try {
      setResult(await quizApi.submit(active.id, Object.entries(answers).map(([question_id, choice_id]) => ({ question_id, choice_id })), token));
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }

  if (demo) return <Shell><Heading sub="Đăng nhập để tạo quiz và lưu kết quả.">Luyện tập ◈</Heading><Card><Text style={{ color: C.muted }}>Không dùng dữ liệu quiz giả trong chế độ thật. Tạo tài khoản để sử dụng quiz lưu trên server.</Text></Card></Shell>;
  return <Shell>
    <Heading sub="Quiz thủ công, chấm điểm và lưu lịch sử trên server.">Luyện tập ◈</Heading>
    {!!error && <Text accessibilityRole="alert" style={{ color: C.danger, marginBottom: 12 }}>{error}</Text>}
    <Card style={{ gap: 10, marginBottom: 18 }}>
      <Label>{active && title ? "Sửa quiz" : "Tạo quiz"}</Label>
      <Field placeholder="Tên quiz" value={title} onChangeText={setTitle} />
      <Field placeholder="Mô tả (không bắt buộc)" value={description} onChangeText={setDescription} multiline />
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 7 }}>
        <Pressable onPress={() => setCourseId(null)}><Pill tint={!courseId ? C.yellow : C.white}>Không gắn môn</Pill></Pressable>
        {courses.map((course) => <Pressable key={course.id} onPress={() => setCourseId(course.id)}><Pill tint={courseId === course.id ? C.yellow : C.white}>{course.title}</Pill></Pressable>)}
      </View>
      <Action title={busy ? "Đang lưu..." : active && title ? "Lưu quiz" : "Tạo quiz"} onPress={saveQuiz} disabled={busy || !title.trim()} />
      {!!active && !!title && <Action title="Hủy sửa" secondary onPress={() => { setActive(null); setTitle(""); setDescription(""); setCourseId(null); }} />}
    </Card>
    <View style={{ gap: 10, marginBottom: 18 }}>
      <Label>Quiz của bạn</Label>
      {quizzes.map((quiz) => <Card key={quiz.id} style={{ gap: 8 }}>
        <Text style={{ fontWeight: "800", color: C.ink }}>{quiz.title} · {quiz.question_count} câu</Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          <Action title="Mở / làm bài" onPress={() => openQuiz(quiz)} secondary />
          <Action title="Sửa thông tin" onPress={() => editQuiz(quiz)} secondary />
          <Action title="Xóa" onPress={() => removeQuiz(quiz)} secondary />
        </View>
      </Card>)}
      {!quizzes.length && <Text style={{ color: C.muted }}>Chưa có quiz.</Text>}
    </View>
    {active?.questions && <View style={{ gap: 10 }}>
      <Card tint={C.softMint} style={{ gap: 10, marginBottom: 18 }}>
        <Label>{editingQuestion ? "Sửa câu hỏi" : `Thêm câu hỏi vào ${active.title}`}</Label>
        <Field placeholder="Nội dung câu hỏi" value={prompt} onChangeText={setPrompt} multiline />
        {choices.map((choice, index) => <View key={index} style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
          <View style={{ flex: 1 }}><Field placeholder={`Đáp án ${index + 1}`} value={choice} onChangeText={(value) => setChoices((old) => old.map((item, i) => i === index ? value : item))} /></View>
          <Pressable onPress={() => setCorrect(index)}><Pill tint={correct === index ? C.softMint : C.white}>{correct === index ? "Đúng" : "Chọn đúng"}</Pill></Pressable>
          {choices.length > 2 && <Pressable onPress={() => { setChoices((old) => old.filter((_, i) => i !== index)); setCorrect((old) => old === index ? 0 : old > index ? old - 1 : old); }}><Pill tint={C.white}>Xóa</Pill></Pressable>}
        </View>)}
        <Action title="Thêm đáp án" secondary onPress={() => setChoices((old) => [...old, ""])} disabled={choices.length >= 8} />
        <Field placeholder="Lời giải thích" value={explanation} onChangeText={setExplanation} multiline />
        <Action title={editingQuestion ? "Lưu câu hỏi" : "Thêm câu hỏi"} onPress={saveQuestion} disabled={busy} />
        {editingQuestion && <Action title="Hủy sửa câu hỏi" secondary onPress={resetQuestionForm} />}
      </Card>
      {active.questions.map((question, index) => <Card key={question.id} style={{ gap: 9, marginBottom: 10 }}>
        <Text style={{ color: C.ink, fontWeight: "800" }}>Câu {index + 1}. {question.prompt}</Text>
        {question.choices.map((choice) => <Pressable key={choice.id} onPress={() => setAnswers((old) => ({ ...old, [question.id]: choice.id }))}>
          <Pill tint={answers[question.id] === choice.id ? C.lavender : C.white}>{choice.content}</Pill>
        </Pressable>)}
        <View style={{ flexDirection: "row", gap: 8 }}><Action title="Sửa" secondary onPress={() => editQuestion(question)} /><Action title="Xóa" secondary onPress={() => removeQuestion(question)} /></View>
      </Card>)}
      {!!active.questions.length && <Action title={busy ? "Đang chấm..." : "Nộp bài"} onPress={submit} disabled={busy} />}
      {!active.questions.length && <Text style={{ color: C.muted }}>Quiz chưa có câu hỏi.</Text>}
    </View>}
    {result && <Card tint={C.softYellow} style={{ gap: 10, marginTop: 18 }}>
      <Label>Kết quả: {result.correct_count}/{result.total_questions} · {result.score_percent}%</Label>
      {result.answers.map((answer) => <View key={answer.question_id} style={{ gap: 3 }}><Text style={{ color: answer.is_correct ? C.ink : C.danger, fontWeight: "700" }}>{answer.prompt}</Text><Text style={{ color: C.muted }}>Bạn chọn: {answer.selected_answer ?? "Chưa trả lời"} · Đáp án: {answer.correct_answer}</Text>{!!answer.explanation && <Text style={{ color: C.muted }}>{answer.explanation}</Text>}</View>)}
    </Card>}
  </Shell>;
}
