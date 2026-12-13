import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, AppState, Pressable, View, useWindowDimensions } from "react-native";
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
import { Action, Card, Icon, IconButton, Sheet, Text } from "./ui";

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
const groupOrder = ["overdue", "today", "upcoming", "undated"] as const;

function taskBadge(task: StudyTask, today: string) {
  const due = task.deadline;
  if (task.completed) return { label: "Xong", tint: C.softMint, color: C.green };
  if (!due) return { label: "Không có hạn", tint: C.canvas, color: C.muted };
  if (due < today) return { label: "Quá hạn", tint: C.softPeach, color: C.danger };
  if (due === today) return { label: "Hôm nay", tint: C.softPeach, color: C.danger };
  const [year, month, day] = today.split("-").map(Number);
  const tomorrow = getLocalDateKey(new Date(year, month - 1, day + 1));
  if (due === tomorrow) return { label: "Ngày mai", tint: C.softYellow, color: "#855000" };
  const date = formatStudyTaskDate(due);
  return { label: due.slice(0, 4) === today.slice(0, 4) ? date.slice(0, 5) : date, tint: C.lavender, color: C.deep };
}

export function StudyTaskPanel({ courses, onRetryCourses, courseId, disabled = false }: Props) {
  const { token, demo } = useAuth();
  const { width, fontScale } = useWindowDimensions();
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
      const sorted = groups ? groupOrder.flatMap((key) => groups[key]) : items;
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

  function renderTask(task: StudyTask, index: number) {
    const courseName = task.course_id && courses.status === "ready"
      ? courses.data.find((course) => course.id === task.course_id)?.title
      : undefined;
    const badge = taskBadge(task, today);
    const fullDate = formatStudyTaskDate(task.deadline);
    const detail = [courseName, task.completed || (task.deadline && task.deadline < today) ? fullDate : null]
      .filter(Boolean).join(" · ");
    const compact = width < 370 || fontScale > 1.2;
    return (
      <View key={task.id} style={{
        paddingVertical: width < 620 ? 10 : 15, borderTopWidth: index ? 1 : 0, borderColor: C.stroke,
        flexDirection: "row", alignItems: "center",
      }}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${task.completed ? "Mở lại" : "Hoàn thành"} ${task.title}`}
          onPress={() => changeCompletion(task)}
          disabled={actionsLocked}
          style={({ pressed }) => ({
            width: 48, minHeight: 48, marginLeft: -12, alignItems: "center", justifyContent: "center",
            opacity: actionsLocked ? 0.5 : pressed ? 0.65 : 1,
          })}
        >
          <View style={{
            width: 22, height: 22, borderRadius: 8, borderWidth: 2, alignItems: "center", justifyContent: "center",
            backgroundColor: task.completed ? C.green : C.white, borderColor: task.completed ? C.green : "#858DA7",
          }}>
            {task.completed && <Icon name="check" size={15} color={C.white} />}
          </View>
        </Pressable>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Sửa ${task.title}`}
          accessibilityHint={[courseName, badge.label, fullDate].filter(Boolean).join(", ")}
          onPress={() => edit(task)}
          disabled={actionsLocked}
          style={({ pressed }) => ({
            flex: 1, minWidth: 0, minHeight: 48, gap: 5, borderRadius: 8,
            flexDirection: compact ? "column" : "row", alignItems: compact ? "flex-start" : "center",
            justifyContent: compact ? "center" : "space-between", backgroundColor: pressed ? C.mist : "transparent",
          })}
        >
          <View style={{ gap: 4, flexShrink: 1, minWidth: 0 }}>
            <Text style={{
              color: task.completed ? C.muted : C.ink, fontSize: width <= 390 ? 14 : 15,
              fontWeight: "800", lineHeight: 21, textDecorationLine: task.completed ? "line-through" : "none",
            }}>
              {task.title}
            </Text>
            {!!detail && <Text style={{ color: C.muted, fontSize: 12, lineHeight: 17 }}>{detail}</Text>}
          </View>
          <Text style={{
            fontSize: 12, fontWeight: "800", lineHeight: 18, color: badge.color, backgroundColor: badge.tint,
            paddingHorizontal: 9, paddingVertical: 5, borderRadius: 18, overflow: "hidden",
          }}>
            {badge.label}
          </Text>
        </Pressable>
        <View style={{ marginRight: -10 }}>
          <IconButton
            name="trash-2" label={`Xóa ${task.title}`} color={C.muted}
            onPress={() => { setError(null); setPendingDelete(task); }}
            disabled={actionsLocked}
          />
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
    const ordered = groups ? groupOrder.flatMap((key) => groups[key]) : page.items;
    return (
      <View style={{ gap: 12 }}>
        {refreshing && <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Đang cập nhật nhiệm vụ…</Text>}
        {!!refreshError && <>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{refreshError}</Text>
          <Action title={done ? "Thử tải lại nhiệm vụ đã hoàn thành" : "Thử tải lại nhiệm vụ"} onPress={() => load(done, { keep: list, limit: list.nextOffset })} secondary />
        </>}
        <View>{ordered.map(renderTask)}</View>
        {!done && page.has_due_today === false && (
          <Text style={{ color: C.muted, fontSize: 13 }}>Bạn không có nhiệm vụ đến hạn hôm nay.</Text>
        )}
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
    <Card style={{ gap: 8 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
        <View style={{ flex: 1, flexDirection: "row", alignItems: "center", gap: 6 }}>
          <Text
            accessibilityRole="header" accessibilityLabel={courseId ? "Nhiệm vụ của môn học" : "Việc học hôm nay"}
            face="heading" style={{ color: C.ink, fontSize: 23, fontWeight: "800", flexShrink: 1 }}
          >
            Việc cần làm
          </Text>
          {active.status === "ready" && (
            <Text style={{
              color: C.deep, backgroundColor: C.lavender, minWidth: 28, paddingHorizontal: 7, lineHeight: 28,
              borderRadius: 16, overflow: "hidden", textAlign: "center", fontSize: 12, fontWeight: "800",
            }}>
              {active.page.items.length}{active.page.has_more ? "+" : ""}
            </Text>
          )}
        </View>
        <IconButton name="plus" label="Thêm nhiệm vụ" onPress={() => edit()} disabled={actionsLocked} outlined />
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
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.green, fontSize: 14 }}>{notice}</Text>}
      {error?.operation === "toggle" && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error.message}</Text>}
      {renderList(active, false)}
      <Action
        title={showCompleted ? "Ẩn nhiệm vụ đã hoàn thành" : "Xem nhiệm vụ đã hoàn thành"}
        onPress={toggleCompleted}
        disabled={busy !== null}
        icon={showCompleted ? "chevron-up" : "chevron-down"}
        tone="quiet"
        compact
      />
      {showCompleted && renderList(completed, true)}
      {pendingDelete && (
        <Sheet title="Xóa nhiệm vụ này?" onClose={() => { if (!pendingMutation.current) setPendingDelete(null); }}>
          <Text style={{ color: C.ink, fontWeight: "700" }}>{pendingDelete.title}</Text>
          {error?.operation === "delete" && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error.message}</Text>}
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
            <Action
              icon="trash-2" tone="danger" title={busy === "delete" ? "Đang xóa…" : "Xác nhận xóa nhiệm vụ"}
              onPress={confirmDelete} disabled={disabled || busy !== null}
            />
            <Action title="Hủy xóa" onPress={() => { setPendingDelete(null); setError(null); }} secondary disabled={busy !== null} />
          </View>
        </Sheet>
      )}
    </Card>
  );
}
