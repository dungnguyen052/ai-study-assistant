import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, AppState, Modal, Pressable, Text, View } from "react-native";
import { useAuth } from "../lib/auth";
import { loadWithTimeout } from "../lib/load";
import {
  formatStudyTaskDate,
  getLocalDateKey,
  groupStudyTasks,
  parseStudyTaskDate,
  studyTaskApi,
  studyTaskErrorMessage,
  validateStudyTaskInput,
  type StudyTask,
  type StudyTaskInput,
  type StudyTaskPage,
} from "../lib/study-tasks";
import { C } from "../theme/tokens";
import { StudyTaskForm, type StudyTaskCourses, type StudyTaskDraft } from "./study-task-form";
import { Action, Card, Label } from "./ui";

export type { StudyTaskCourses } from "./study-task-form";

type Props = {
  courses: StudyTaskCourses;
  onRetryCourses: () => void;
  courseId?: string;
  disabled?: boolean;
};

type ReadyList = {
  status: "ready";
  page: StudyTaskPage;
  nextOffset: number;
  loadingMore?: boolean;
  moreError?: string;
  refreshing?: boolean;
  refreshError?: string;
};
type TaskList = { status: "loading" } | { status: "error"; message: string } | ReadyList;
type Mutation = "save" | "delete" | "toggle";
type LoadOptions = { append?: ReadyList; keep?: ReadyList; limit?: number };

const previewSize = 5;
const groupLabels = [
  { key: "overdue", title: "Quá hạn", color: C.danger },
  { key: "today", title: "Hôm nay", color: C.indigo },
  { key: "upcoming", title: "Sắp đến hạn", color: C.ink },
  { key: "undated", title: "Không có hạn", color: C.muted },
] as const;

export function StudyTaskPanel({ courses, onRetryCourses, courseId, disabled = false }: Props) {
  const { token, demo } = useAuth();
  const [active, setActive] = useState<TaskList>({ status: "loading" });
  const [completed, setCompleted] = useState<TaskList>({ status: "loading" });
  const [today, setToday] = useState(getLocalDateKey);
  const [showCompleted, setShowCompleted] = useState(false);
  const [draft, setDraft] = useState<StudyTaskDraft | null>(null);
  const [pendingDelete, setPendingDelete] = useState<StudyTask | null>(null);
  const [busy, setBusy] = useState<Mutation | null>(null);
  const [error, setError] = useState<{ operation: Mutation; message: string } | null>(null);
  const [notice, setNotice] = useState("");
  const lists = useRef({ active, completed });
  lists.current = { active, completed };
  const pendingReads = useRef<{ active?: AbortController; completed?: AbortController }>({});
  const pendingMutation = useRef<Mutation | null>(null);
  const completedOpen = useRef(false);
  const activeDate = useRef(today);
  const focused = useRef(false);
  const mounted = useRef(false);
  const scope = useMemo(() => ({ token, demo, courseId }), [token, demo, courseId]);
  const currentScope = useRef(scope);
  currentScope.current = scope;

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    setActive({ status: "loading" });
    setCompleted({ status: "loading" });
    completedOpen.current = false;
    pendingMutation.current = null;
    setShowCompleted(false);
    setDraft(null);
    setPendingDelete(null);
    setBusy(null);
    setError(null);
    setNotice("");
  }, [scope]);

  const load = useCallback((done: boolean, { append, keep, limit = previewSize }: LoadOptions = {}) => {
    if (!token || demo) return;

    const key = done ? "completed" : "active";
    const setList = done ? setCompleted : setActive;
    if (append && pendingReads.current[key] && !pendingReads.current[key]?.signal.aborted) return;
    pendingReads.current[key]?.abort();
    const controller = new AbortController();
    pendingReads.current[key] = controller;
    if (append) setList({ ...append, loadingMore: true, moreError: undefined });
    else if (keep) setList({ ...keep, refreshing: true, refreshError: undefined });
    else setList({ status: "loading" });

    const date = getLocalDateKey();
    if (!done) {
      activeDate.current = date;
      setToday(date);
    }
    const offset = append?.nextOffset ?? 0;
    void loadWithTimeout((signal) => studyTaskApi.list(token, {
      completed: done,
      courseId,
      limit,
      offset,
      today: done ? undefined : date,
    }, signal), controller.signal).then((page) => {
      if (controller.signal.aborted || currentScope.current !== scope) return;
      const nextOffset = offset + page.items.length;
      if (append) {
        const tasks = new Map(append.page.items.map((item) => [item.id, item]));
        for (const item of page.items) tasks.set(item.id, item);
        setList({ status: "ready", page: { ...page, items: Array.from(tasks.values()) }, nextOffset });
      } else {
        setList({ status: "ready", page, nextOffset });
      }
    }).catch((reason: unknown) => {
      if (controller.signal.aborted || currentScope.current !== scope) return;
      const message = studyTaskErrorMessage(reason);
      if (append) setList({ ...append, loadingMore: false, moreError: message });
      else if (keep) setList({ ...keep, refreshing: false, refreshError: message });
      else setList({ status: "error", message });
    }).finally(() => {
      if (pendingReads.current[key] === controller) delete pendingReads.current[key];
    });
  }, [token, demo, courseId, scope]);

  useFocusEffect(useCallback(() => {
    focused.current = true;
    load(false);
    if (completedOpen.current) load(true);
    return () => {
      focused.current = false;
      pendingReads.current.active?.abort();
      pendingReads.current.completed?.abort();
    };
  }, [load]));

  useEffect(() => {
    const subscription = AppState.addEventListener("change", (state) => {
      if (state === "active" && focused.current && getLocalDateKey() !== activeDate.current) {
        load(false);
      }
    });
    return () => subscription.remove();
  }, [load]);

  function isCurrent() {
    return mounted.current && currentScope.current === scope;
  }

  function reconcile(done: boolean, changed: StudyTask | void, removedId?: string) {
    const current = done ? lists.current.completed : lists.current.active;
    const previous = current.status === "ready" ? current : undefined;
    const limit = Math.min(100, Math.max(previewSize, previous?.nextOffset ?? 0));
    const items = previous?.page.items.filter((item) => item.id !== (changed?.id ?? removedId)) ?? [];
    const matches = changed && changed.completed === done && (!courseId || changed.course_id === courseId);
    if (matches) items.unshift(changed);

    let keep: ReadyList | undefined;
    if (previous || matches) {
      const groups = done ? null : groupStudyTasks(items, getLocalDateKey());
      const sorted = groups ? groupLabels.flatMap(({ key }) => groups[key]) : items;
      keep = {
        status: "ready",
        page: { items: sorted.slice(0, limit), has_more: false, has_due_today: null },
        nextOffset: limit,
      };
    }
    load(done, { keep, limit });
  }

  async function mutate<T extends StudyTask | void>(operation: Mutation, request: () => Promise<T>, onSuccess: (result: T) => void, removedId?: string) {
    if (!token || disabled || pendingMutation.current) return;

    pendingMutation.current = operation;
    setBusy(operation);
    setError(null);
    setNotice("");
    try {
      const result = await request();
      if (!isCurrent()) return;
      onSuccess(result);
      if (focused.current) {
        reconcile(false, result, removedId);
        if (completedOpen.current) reconcile(true, result, removedId);
      }
    } catch (reason) {
      if (isCurrent()) setError({ operation, message: studyTaskErrorMessage(reason) });
    } finally {
      if (isCurrent()) {
        pendingMutation.current = null;
        setBusy(null);
      }
    }
  }

  function edit(task?: StudyTask) {
    setError(null);
    setNotice("");
    setDraft(task ? {
      id: task.id,
      title: task.title,
      deadlineText: task.deadline ? formatStudyTaskDate(task.deadline) : "",
      course_id: task.course_id,
    } : { title: "", deadlineText: "", course_id: courseId ?? null });
  }

  function save() {
    if (!draft || !token || disabled || pendingMutation.current) return;

    const deadline = parseStudyTaskDate(draft.deadlineText);
    const input: StudyTaskInput = { title: draft.title, course_id: draft.course_id, deadline: deadline ?? null };
    const message = validateStudyTaskInput(input) ?? (deadline === undefined ? "Nhập ngày hợp lệ theo định dạng DD/MM/YYYY." : "");
    if (message) {
      setError({ operation: "save", message });
      return;
    }
    const taskId = draft.id;
    void mutate("save", () => taskId ? studyTaskApi.update(taskId, input, token) : studyTaskApi.create(input, token), (saved) => {
      setDraft(null);
      setNotice(taskId ? `Đã cập nhật “${saved.title}”.` : `Đã thêm “${saved.title}”.`);
    });
  }

  function changeCompletion(task: StudyTask) {
    if (!token) return;
    void mutate("toggle", () => studyTaskApi.update(task.id, { completed: !task.completed }, token), (saved) => {
      setNotice(saved.completed ? `Đã hoàn thành “${saved.title}”.` : `Đã mở lại “${saved.title}”.`);
    });
  }

  function confirmDelete() {
    if (!token || !pendingDelete) return;
    const task = pendingDelete;
    void mutate("delete", () => studyTaskApi.remove(task.id, token), () => {
      setPendingDelete(null);
      setNotice(`Đã xóa “${task.title}”.`);
    }, task.id);
  }

  function toggleCompleted() {
    const visible = !completedOpen.current;
    completedOpen.current = visible;
    setShowCompleted(visible);
    if (visible) load(true);
    else pendingReads.current.completed?.abort();
  }

  const actionsLocked = disabled || busy !== null || draft !== null || pendingDelete !== null;

  function renderTask(task: StudyTask) {
    const courseName = !courseId && task.course_id && courses.status === "ready"
      ? courses.data.find((course) => course.id === task.course_id)?.title
      : undefined;
    return (
      <View key={task.id} style={{ paddingVertical: 9, borderBottomWidth: 1, borderColor: C.stroke, gap: 8, flexDirection: "row", flexWrap: "wrap", alignItems: "center" }}>
        <View style={{ flexGrow: 1, flexBasis: 135, gap: 4 }}>
          <Text style={{ color: C.ink, fontSize: 15, fontWeight: "800" }}>{task.title}</Text>
          {!!courseName && <Text style={{ color: C.muted, fontSize: 13 }}>{courseName}</Text>}
          {task.deadline && <Text style={{ color: C.muted, fontSize: 13 }}>{formatStudyTaskDate(task.deadline)}</Text>}
        </View>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 4 }}>
          <TaskAction title={task.completed ? "Mở lại" : "Hoàn thành"} task={task} onPress={() => changeCompletion(task)} disabled={actionsLocked} primary />
          <TaskAction title="Sửa" task={task} onPress={() => edit(task)} disabled={actionsLocked} />
          <TaskAction title="Xóa" task={task} onPress={() => { setError(null); setPendingDelete(task); }} disabled={actionsLocked} />
        </View>
      </View>
    );
  }

  function renderList(list: TaskList, done: boolean) {
    if (list.status === "loading") {
      return <View style={{ flexDirection: "row", gap: 8 }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang tải nhiệm vụ…</Text></View>;
    }
    if (list.status === "error") {
      return (
        <View style={{ gap: 8 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{list.message}</Text>
          <Action title={done ? "Thử tải lại nhiệm vụ đã hoàn thành" : "Thử tải lại nhiệm vụ"} onPress={() => load(done)} secondary />
        </View>
      );
    }
    const { page, loadingMore, moreError, refreshing, refreshError } = list;
    if (!refreshing && !refreshError && page.items.length === 0) {
      return <Text style={{ color: C.muted }}>{done ? "Chưa có nhiệm vụ đã hoàn thành." : "Chưa có nhiệm vụ đang mở."}</Text>;
    }

    const groups = done ? null : groupStudyTasks(page.items, today);
    return (
      <View style={{ gap: 12 }}>
        {refreshing && <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Đang cập nhật nhiệm vụ…</Text>}
        {!!refreshError && <>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{refreshError}</Text>
          <Action title={done ? "Thử tải lại nhiệm vụ đã hoàn thành" : "Thử tải lại nhiệm vụ"} onPress={() => load(done, { keep: list, limit: list.nextOffset })} secondary />
        </>}
        {!done && page.has_due_today === false && <Text style={{ color: C.muted }}>Bạn không có nhiệm vụ đến hạn hôm nay.</Text>}
        {groups ? groupLabels.map(({ key, title, color }) => groups[key].length > 0 && (
          <View key={key} style={{ gap: 4 }}>
            <Text accessibilityRole="header" style={{ color, fontSize: 14, fontWeight: "800" }}>{title}</Text>
            {groups[key].map(renderTask)}
          </View>
        )) : page.items.map(renderTask)}
        {!!moreError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{moreError}</Text>}
        {!refreshing && !refreshError && page.has_more && (
          <Action
            title={loadingMore ? "Đang tải thêm…" : moreError ? "Thử tải thêm" : done ? "Xem thêm nhiệm vụ đã hoàn thành" : "Xem thêm"}
            onPress={() => load(done, { append: list })}
            secondary
            disabled={loadingMore || busy !== null}
          />
        )}
      </View>
    );
  }

  if (demo || !token) return null;

  return (
    <Card style={{ gap: 14, marginBottom: 24 }}>
      <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <Label>{courseId ? "Nhiệm vụ của môn học" : "Việc học hôm nay"}</Label>
        {!draft && <Action title="Thêm nhiệm vụ" onPress={() => edit()} disabled={actionsLocked} />}
      </View>
      {draft && (
        <StudyTaskForm
          draft={draft}
          courses={courses}
          onRetryCourses={onRetryCourses}
          busy={busy === "save"}
          disabled={disabled}
          error={error?.operation === "save" ? error.message : ""}
          onChange={(patch) => setDraft((old) => old ? { ...old, ...patch } : old)}
          onSave={save}
          onCancel={() => { if (!pendingMutation.current) { setDraft(null); setError(null); } }}
        />
      )}
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo }}>{notice}</Text>}
      {error?.operation === "toggle" && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error.message}</Text>}
      {renderList(active, false)}
      <Action
        title={showCompleted ? "Ẩn nhiệm vụ đã hoàn thành" : "Xem nhiệm vụ đã hoàn thành"}
        onPress={toggleCompleted}
        disabled={busy !== null}
        secondary
      />
      {showCompleted && renderList(completed, true)}
      <Modal visible={pendingDelete !== null} transparent animationType="fade" onRequestClose={() => { if (!pendingMutation.current) setPendingDelete(null); }}>
        <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
          <Card style={{ width: "100%", maxWidth: 480, gap: 12 }}>
            <Label>Xóa nhiệm vụ này?</Label>
            <Text style={{ color: C.ink, fontWeight: "700" }}>{pendingDelete?.title}</Text>
            {error?.operation === "delete" && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error.message}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={busy === "delete" ? "Đang xóa…" : "Xác nhận xóa nhiệm vụ"} onPress={confirmDelete} disabled={disabled || busy !== null} />
              <Action title="Hủy xóa" onPress={() => { setPendingDelete(null); setError(null); }} secondary disabled={busy !== null} />
            </View>
          </Card>
        </View>
      </Modal>
    </Card>
  );
}

function TaskAction({ title, task, onPress, disabled, primary = false }: {
  title: string;
  task: StudyTask;
  onPress: () => void;
  disabled: boolean;
  primary?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${title} ${task.title}`}
      onPress={onPress}
      disabled={disabled}
      style={{ backgroundColor: primary ? C.softMint : C.white, borderRadius: 10, paddingHorizontal: 9, minHeight: 44, minWidth: 44, justifyContent: "center", alignItems: "center", opacity: disabled ? 0.5 : 1 }}
    >
      <Text style={{ color: C.indigo, fontSize: 13, fontWeight: "700" }}>{title}</Text>
    </Pressable>
  );
}
