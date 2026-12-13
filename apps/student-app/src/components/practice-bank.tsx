import { useCallback, useEffect, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, View, useWindowDimensions } from "react-native";
import { useAuth } from "../lib/auth";
import { courseApi } from "../lib/courses";
import { loadWithTimeout } from "../lib/load";
import { practiceApi, practiceErrorMessage, type QuizSet, type PracticeSummary } from "../lib/practice";
import { C } from "../theme/tokens";
import { CourseChoices, CoursePicker } from "./course-picker";
import { PracticeQuizEditor } from "./practice-quiz-editor";
import { PracticeColumns, ScoreRing, StudyBanner, practiceStyles as s } from "./practice-ui";
import { Action, Card, Field, Heading, Icon, Label, Pill, Sheet, Text } from "./ui";

type Props = {
  courseId?: string;
  onStart: (quiz: QuizSet) => void;
  startingQuizId?: string | null;
  onHistory: () => void;
  onOpenProgress: () => void;
  onOpenResult: (id: string) => void;
  pending: boolean;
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

function LastPractice({ onHistory, onOpenProgress, onOpenResult, pending }: Props) {
  const { token, demo } = useAuth();
  const [latest, setLatest] = useState<PracticeSummary | null>();
  const [failed, setFailed] = useState(false);
  useFocusEffect(useCallback(() => {
    if (demo || !token) return;
    const controller = new AbortController();
    setFailed(false);
    void loadWithTimeout((signal) => practiceApi.listAttempts(token, { limit: 1 }, signal), controller.signal)
      .then(({ items }) => { if (!controller.signal.aborted) setLatest(items[0] ?? null); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [token, demo]));
  return (
    <Card style={{ gap: 12 }}>
      <View style={s.between}>
        <Label>Lượt gần nhất</Label>
        <Action title="Tiến độ" accessibilityLabel="Xem tiến độ" tone="quiet" icon="arrow-right" onPress={onOpenProgress} disabled={pending} compact />
      </View>
      {failed ? <Text style={s.muted}>Chưa tải được lượt gần nhất.</Text>
        : latest === undefined ? <ActivityIndicator color={C.indigo} />
        : latest === null ? <Text style={s.muted}>Lượt làm gần nhất sẽ xuất hiện ở đây sau khi bạn nộp bài.</Text>
        : <>
          <View style={s.row}>
            <ScoreRing value={latest.score} size={84} />
            <View style={{ flex: 1, gap: 3 }}>
              <Text style={s.small}>{latest.source_attempt_id ? "Ôn câu sai" : "Bài gốc"}</Text>
              <Text style={s.body}>{latest.quiz_title}</Text>
              <Text style={s.small}>Đúng {latest.correct_count}/{latest.question_count} câu</Text>
            </View>
          </View>
          <Action title="Xem lại bài làm" icon="history" onPress={() => onOpenResult(latest.id)} disabled={pending} secondary />
        </>}
      <Action title="Lịch sử luyện tập" tone="quiet" onPress={onHistory} disabled={pending} compact />
    </Card>
  );
}

export function PracticeBank(props: Props) {
  const { courseId, onStart, startingQuizId, pending } = props;
  const { width } = useWindowDimensions();
  const compact = width < 640;
  const router = useRouter();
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

  const locked = saving || pending;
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

  function cancelDraft() {
    if (!pendingSave.current) setDraft(null);
  }

  return (
    <View>
      <View style={{ flexDirection: "row", gap: 10 }}>
        <View style={{ flex: 1 }}><Heading sub="Chọn một bộ để bắt đầu.">Luyện tập</Heading></View>
        <View style={{ paddingTop: compact ? 0 : 8 }}>
          <Action title="Tạo bộ" accessibilityLabel="Tạo bộ câu hỏi" icon="plus" compact={compact}
            onPress={() => { setDraft({ title: "", courseId: filter }); setCreateError(""); }} disabled={locked} />
        </View>
      </View>
      <PracticeColumns aside={<>
        <StudyBanner title="Ôn cùng Mây" description="Tạo bài từ ghi chú hoặc tài liệu.">
          <Action title="Tạo với AI" icon="sparkles" compact disabled={locked}
            onPress={() => router.push({ pathname: "/tutor", params: { mode: "practice" } })} />
        </StudyBanner>
        <LastPractice {...props} />
      </>}>
        <Card style={{ gap: 16 }}>
          <View style={s.between}>
            <Label>Bộ câu hỏi</Label>
            <Action title={filter ? courseName(filter) ?? "Môn đã chọn" : "Tất cả môn"} icon="list-filter"
              accessibilityLabel={`Môn học: ${filter ? courseName(filter) ?? "Môn đã chọn" : "Tất cả"}`}
              onPress={() => setPicker("filter")} secondary compact disabled={locked || draft !== null} />
          </View>
          {catalog.status === "loading" && <View style={s.row}><ActivityIndicator color={C.indigo} /><Text style={s.muted}>Đang tải bộ câu hỏi…</Text></View>}
          {catalog.status === "error" && <>
            <Text accessibilityRole="alert" style={{ color: C.danger }}>{catalog.message}</Text>
            <Action title="Thử tải lại bộ câu hỏi" onPress={() => load()} secondary />
          </>}
          {catalog.status === "ready" && catalog.items.length === 0 && (
            <View style={{ ...s.panel, backgroundColor: C.paper }}>
              <Text style={s.muted}>{filter ? "Môn học này chưa có bộ câu hỏi." : "Bạn chưa có bộ câu hỏi nào."}</Text>
              <Text style={s.small}>Tạo bộ mới rồi thêm câu hỏi để bắt đầu luyện tập.</Text>
            </View>
          )}
          {catalog.status === "ready" && catalog.items.map((quiz) => (
            <View key={quiz.id} style={{ ...s.inset, padding: compact ? 14 : 18 }}>
              <View style={s.row}>
                <View style={{ width: compact ? 40 : 44, height: compact ? 40 : 44, alignItems: "center", justifyContent: "center", borderRadius: 14, backgroundColor: C.lavender }}>
                  <Icon name="layers" color={C.deep} size={22} />
                </View>
                <View style={{ flex: 1, gap: 2 }}>
                  <Text style={s.small}>{quiz.course_title ?? "Chưa thuộc môn học"}</Text>
                  <Text face="heading" style={{ fontWeight: "700", fontSize: 20 }}>{quiz.title}</Text>
                </View>
                <Pill tint={C.canvas}>{quiz.question_count} câu</Pill>
              </View>
              <View style={s.actions}>
                <Action title={startingQuizId === quiz.id ? "Đang mở…" : "Bắt đầu"} accessibilityLabel={startingQuizId === quiz.id ? "Đang mở lượt luyện tập…" : "Bắt đầu luyện tập"}
                  icon="play" compact onPress={() => onStart(quiz)} disabled={locked || draft !== null || quiz.question_count === 0} />
                <Action title="Quản lý bộ" icon="chevron-right" accessibilityLabel="Quản lý bộ câu hỏi"
                  onPress={() => setSelected(quiz)} tone="quiet" compact disabled={locked || draft !== null} />
              </View>
            </View>
          ))}
          {catalog.status === "ready" && !!catalog.moreError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{catalog.moreError}</Text>}
          {catalog.status === "ready" && catalog.hasMore && (
            <Action title={catalog.loadingMore ? "Đang tải thêm…" : catalog.moreError ? "Thử tải thêm" : "Xem thêm bộ câu hỏi"} onPress={() => load(catalog)} secondary disabled={locked || catalog.loadingMore} />
          )}
        </Card>
      </PracticeColumns>
      {draft && (
        <Sheet title={picker === "create" ? "Chọn môn học cho bộ câu hỏi" : "Tạo bộ câu hỏi"}
          onClose={picker === "create" ? () => setPicker(null) : cancelDraft}>
          {picker === "create" ? <>
            <CourseChoices courses={courseOptions} options={[]} selectedId={draft.courseId}
              loading={courses.status === "loading"} error={courses.status === "error" ? "Không thể tải danh sách môn học." : ""}
              onRetry={loadCourses} onSelect={chooseCourse} />
            <Action title="Quay lại" secondary onPress={() => setPicker(null)} />
          </> : <>
            <Field label="Tên bộ câu hỏi" placeholder="Tên bộ câu hỏi" value={draft.title}
              onChangeText={(title) => setDraft((old) => old ? { ...old, title } : old)} editable={!locked} />
            <View style={{ gap: 6 }}>
              <Text style={s.body}>Môn học</Text>
              <Action title={draft.courseId ? `Môn học: ${courseName(draft.courseId) ?? "Môn đã chọn"}` : "Chọn môn học"}
                icon="chevron-down" onPress={() => setPicker("create")} secondary disabled={locked} />
            </View>
            {!!createError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{createError}</Text>}
            <View style={s.actions}>
              <Action title={saving ? "Đang lưu…" : "Lưu bộ câu hỏi"} icon="check" onPress={create} disabled={locked} />
              <Action title="Hủy" onPress={cancelDraft} secondary disabled={locked} />
            </View>
          </>}
        </Sheet>
      )}
      <CoursePicker
        visible={picker === "filter"} title="Lọc bộ câu hỏi theo môn học"
        courses={courseOptions} options={[allCourses]} selectedId={filter ?? allCourses.id}
        loading={courses.status === "loading"} error={courses.status === "error" ? "Không thể tải danh sách môn học." : ""}
        onRetry={loadCourses} onSelect={chooseCourse} onClose={() => setPicker(null)}
      />
    </View>
  );
}
