import { useCallback, useEffect, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, Text, View } from "react-native";
import { useAuth } from "../lib/auth";
import { courseApi } from "../lib/courses";
import { loadWithTimeout } from "../lib/load";
import { practiceApi, practiceErrorMessage, type QuizSet } from "../lib/practice";
import { C } from "../theme/tokens";
import { CoursePicker } from "./course-picker";
import { PracticeQuizEditor } from "./practice-quiz-editor";
import { Action, Card, Field, Label } from "./ui";

type Props = {
  courseId?: string;
  onStart: (quiz: QuizSet) => void;
  startingQuizId?: string | null;
};

type QuizList = {
  status: "ready";
  items: QuizSet[];
  nextOffset: number;
  hasMore: boolean;
  loadingMore?: boolean;
  moreError?: string;
};
type ListState = { status: "loading" } | { status: "error"; message: string } | QuizList;
type CourseState = { status: "loading" | "error" } | { status: "ready"; items: { id: string; title: string }[] };
type Draft = { title: string; courseId?: string };

const pageSize = 12;
const allCourses = { id: "all", title: "Tất cả bộ câu hỏi" };

export function PracticeBank({ courseId, onStart, startingQuizId }: Props) {
  const { token, demo } = useAuth();
  const [filter, setFilter] = useState(courseId);
  const [catalog, setCatalog] = useState<ListState>({ status: "loading" });
  const [courses, setCourses] = useState<CourseState>({ status: "loading" });
  const [selected, setSelected] = useState<QuizSet | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [picker, setPicker] = useState<"filter" | "create" | null>(null);
  const [saving, setSaving] = useState(false);
  const [createError, setCreateError] = useState("");
  const pendingCatalog = useRef<AbortController | null>(null);
  const pendingCourses = useRef<AbortController | null>(null);
  const pendingSave = useRef(false);
  const mounted = useRef(false);
  const activeToken = useRef(token);
  activeToken.current = token;

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  const load = useCallback((previous?: QuizList) => {
    if (!token || demo) return;
    if (previous && pendingCatalog.current && !pendingCatalog.current.signal.aborted) return;
    pendingCatalog.current?.abort();
    const controller = new AbortController();
    pendingCatalog.current = controller;
    setCatalog(previous ? { ...previous, loadingMore: true, moreError: undefined } : { status: "loading" });
    const offset = previous?.nextOffset ?? 0;
    void loadWithTimeout((signal) => practiceApi.listQuizzes(token, { courseId: filter, limit: pageSize, offset }, signal), controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        const items = new Map(previous?.items.map((item) => [item.id, item]));
        for (const item of page.items) items.set(item.id, item);
        setCatalog({ status: "ready", items: Array.from(items.values()), hasMore: page.has_more, nextOffset: offset + page.items.length });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const message = practiceErrorMessage(error);
        setCatalog(previous ? { ...previous, loadingMore: false, moreError: message } : { status: "error", message });
      })
      .finally(() => {
        if (pendingCatalog.current === controller) pendingCatalog.current = null;
      });
  }, [token, demo, filter]);

  const loadCourses = useCallback(() => {
    if (!token || demo) return;
    pendingCourses.current?.abort();
    const controller = new AbortController();
    pendingCourses.current = controller;
    setCourses({ status: "loading" });
    void loadWithTimeout((signal) => courseApi.list(token, signal), controller.signal)
      .then((items) => { if (!controller.signal.aborted) setCourses({ status: "ready", items }); })
      .catch(() => { if (!controller.signal.aborted) setCourses({ status: "error" }); });
  }, [token, demo]);

  useFocusEffect(useCallback(() => {
    load();
    return () => pendingCatalog.current?.abort();
  }, [load]));
  useFocusEffect(useCallback(() => {
    loadCourses();
    return () => pendingCourses.current?.abort();
  }, [loadCourses]));

  const locked = saving || Boolean(startingQuizId);
  const courseOptions = courses.status === "ready" ? courses.items : [];
  const courseName = (id?: string) => courseOptions.find((course) => course.id === id)?.title;

  function chooseCourse(id: string) {
    if (picker === "filter") {
      const value = id === allCourses.id ? undefined : id;
      if (value !== filter) {
        pendingCatalog.current?.abort();
        setCatalog({ status: "loading" });
        setFilter(value);
      }
    } else {
      setDraft((old) => old ? { ...old, courseId: id } : old);
    }
    setPicker(null);
  }

  async function create() {
    if (!token || !draft || locked || pendingSave.current) return;
    const title = draft.title.trim();
    if (!title || Array.from(title).length > 160) {
      setCreateError(!title ? "Vui lòng nhập tên bộ câu hỏi." : "Tên bộ câu hỏi không được dài quá 160 ký tự.");
      return;
    }
    if (!draft.courseId) {
      setCreateError("Vui lòng chọn môn học cho bộ câu hỏi.");
      return;
    }
    pendingSave.current = true;
    setSaving(true);
    setCreateError("");
    try {
      const quiz = await practiceApi.createQuiz({ title, course_id: draft.courseId }, token);
      if (!mounted.current || activeToken.current !== token) return;
      if (!filter || quiz.course_id === filter) {
        pendingCatalog.current?.abort();
        setCatalog((current) => {
          if (current.status !== "ready") return current;
          const items = current.items.filter((item) => item.id !== quiz.id);
          return {
            ...current,
            items: [quiz, ...items],
            nextOffset: current.nextOffset + (items.length === current.items.length ? 1 : 0),
            loadingMore: false,
            moreError: undefined,
          };
        });
      }
      setDraft(null);
      setSelected(quiz);
    } catch (error) {
      if (mounted.current && activeToken.current === token) setCreateError(practiceErrorMessage(error));
    } finally {
      if (mounted.current && activeToken.current === token) {
        pendingSave.current = false;
        setSaving(false);
      }
    }
  }

  function updateQuiz(quiz: QuizSet) {
    setSelected(quiz);
    setCatalog((current) => current.status === "ready" ? {
      ...current,
      items: current.items.map((item) => item.id === quiz.id ? quiz : item),
    } : current);
  }

  if (demo || !token) return null;
  if (selected) {
    return <PracticeQuizEditor
      key={selected.id}
      quiz={selected}
      onStart={onStart}
      starting={Boolean(startingQuizId)}
      onUpdate={updateQuiz}
      onClose={() => { setSelected(null); if (catalog.status !== "ready") load(); }}
      onDeleted={() => { setSelected(null); load(); }}
    />;
  }

  return (
    <View style={{ gap: 14 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
        <Label>Ngân hàng câu hỏi</Label>
        {!draft && <Action title="Tạo bộ câu hỏi" onPress={() => { setDraft({ title: "", courseId: filter }); setCreateError(""); }} disabled={locked} />}
      </View>
      <Action title={`Môn học: ${filter ? courseName(filter) ?? "Môn đã chọn" : "Tất cả"}`} onPress={() => setPicker("filter")} secondary disabled={locked || draft !== null} />
      {draft && (
        <Card tint={C.canvas} style={{ gap: 12 }}>
          <Label>Tạo bộ câu hỏi</Label>
          <Field placeholder="Tên bộ câu hỏi" value={draft.title} onChangeText={(title) => setDraft((old) => old ? { ...old, title } : old)} editable={!locked} />
          <Action
            title={draft.courseId ? `Môn học: ${courseName(draft.courseId) ?? "Môn đã chọn"}` : "Chọn môn học"}
            onPress={() => setPicker("create")}
            secondary
            disabled={locked}
          />
          {!!createError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{createError}</Text>}
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
            <Action title={saving ? "Đang lưu…" : "Lưu bộ câu hỏi"} onPress={create} disabled={locked} />
            <Action title="Hủy" onPress={() => { if (!pendingSave.current) setDraft(null); }} secondary disabled={locked} />
          </View>
        </Card>
      )}
      {catalog.status === "loading" && <View style={{ flexDirection: "row", gap: 10 }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang tải bộ câu hỏi…</Text></View>}
      {catalog.status === "error" && (
        <Card style={{ gap: 10 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{catalog.message}</Text>
          <Action title="Thử tải lại bộ câu hỏi" onPress={() => load()} secondary />
        </Card>
      )}
      {catalog.status === "ready" && catalog.items.length === 0 && (
        <Card><Text style={{ color: C.muted }}>{filter ? "Môn học này chưa có bộ câu hỏi." : "Bạn chưa có bộ câu hỏi nào."}</Text></Card>
      )}
      {catalog.status === "ready" && catalog.items.map((quiz) => (
        <Card key={quiz.id} style={{ gap: 10 }}>
          <Label>{quiz.title}</Label>
          <Text style={{ color: C.muted }}>{quiz.course_title ?? "Chưa thuộc môn học"} · {quiz.question_count} câu hỏi</Text>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
            <Action title="Quản lý bộ câu hỏi" onPress={() => setSelected(quiz)} secondary disabled={locked || draft !== null} />
            <Action
              title={startingQuizId === quiz.id ? "Đang mở lượt luyện tập…" : "Bắt đầu luyện tập"}
              onPress={() => onStart(quiz)}
              disabled={locked || draft !== null || quiz.question_count === 0}
            />
          </View>
        </Card>
      ))}
      {catalog.status === "ready" && !!catalog.moreError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{catalog.moreError}</Text>}
      {catalog.status === "ready" && catalog.hasMore && (
        <Action title={catalog.loadingMore ? "Đang tải thêm…" : catalog.moreError ? "Thử tải thêm" : "Xem thêm bộ câu hỏi"} onPress={() => load(catalog)} secondary disabled={locked || catalog.loadingMore} />
      )}
      <CoursePicker
        visible={picker !== null}
        title={picker === "filter" ? "Lọc bộ câu hỏi theo môn học" : "Chọn môn học cho bộ câu hỏi"}
        courses={courseOptions}
        options={picker === "filter" ? [allCourses] : []}
        loading={courses.status === "loading"}
        error={courses.status === "error" ? "Không thể tải danh sách môn học." : ""}
        onRetry={loadCourses}
        onSelect={chooseCourse}
        onClose={() => setPicker(null)}
      />
    </View>
  );
}
