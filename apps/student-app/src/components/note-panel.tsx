import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Pressable, View, useWindowDimensions } from "react-native";
import {
  CourseChoices, CoursePicker, LibraryBack, LibraryGrid, LibraryHeader, LibrarySearch,
} from "./course-picker";
import { Action, Card, Field, Icon, IconButton, Label, Pill, Sheet, Text } from "./ui";
import { C } from "../theme/tokens";
import { sampleNotes } from "../data/demo";
import { useAuth } from "../lib/auth";
import { ApiError, type Course, type Note } from "../lib/api";
import { courseApi } from "../lib/courses";
import { recordLearningOpen } from "../lib/learning";
import { loadWithTimeout } from "../lib/load";
import { noteApi, noteErrorMessage, validateNoteInput, type NoteInput } from "../lib/notes";
import { normalizeSearchText } from "../lib/search";

type Draft = NoteInput & { id?: string };

export function NotePanel({
  courseId, disabled = false, openId, onOpenHandled, onRead, embedded = false,
  onCountChange, compose = false, onComposeHandled,
}: {
  embedded?: boolean;
  onCountChange?: (count: number | undefined) => void;
  onRead?: () => void;
  compose?: boolean;
  onComposeHandled?: () => void;
  courseId?: string;
  disabled?: boolean;
  openId?: string;
  onOpenHandled?: () => void;
}) {
  const { token, demo } = useAuth();
  const { width } = useWindowDimensions();
  const router = useRouter();
  const [searchOpen, setSearchOpen] = useState(false);
  const [notes, setNotes] = useState<Note[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(!demo);
  const [coursesLoading, setCoursesLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [coursesError, setCoursesError] = useState("");
  const [actionError, setActionError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [notice, setNotice] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState<"save" | "delete" | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Note | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [resumed, setResumed] = useState<string | null>(null);
  const [picker, setPicker] = useState<"filter" | "draft" | null>(null);
  const handledOpen = useRef<string | null>(null);
  const operation = useRef(false);
  const pendingLoad = useRef<AbortController | null>(null);
  const pendingCourses = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  const scope = useMemo(() => ({ token, courseId, demo }), [token, courseId, demo]);
  const currentScope = useRef(scope);
  currentScope.current = scope;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      pendingLoad.current?.abort();
      pendingCourses.current?.abort();
    };
  }, []);

  useEffect(() => {
    setNotes([]);
    setCourses([]);
    setFilter("all");
    setQuery("");
    setSearchOpen(false);
    setDraft(null);
    setPendingDelete(null);
    setExpanded(null);
    setResumed(null);
    setPicker(null);
    setLoadError("");
    setCoursesError("");
    setCoursesLoading(false);
    setActionError("");
    setHistoryError("");
    setNotice("");
    setBusy(null);
    operation.current = false;
  }, [scope]);

  const refresh = useCallback(() => {
    pendingLoad.current?.abort();
    if (demo || !token) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    pendingLoad.current = controller;
    setLoading(true);
    setLoadError("");
    const selectedCourse = courseId || (filter !== "all" && filter !== "unassigned" ? filter : undefined);
    loadWithTimeout((signal) => noteApi.list(token, {
      courseId: selectedCourse,
      unassigned: !selectedCourse && filter === "unassigned",
    }, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setNotes(data); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(noteErrorMessage(err));
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) setNotes([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          pendingLoad.current = null;
          setLoading(false);
        }
      });
  }, [token, demo, courseId, filter]);

  const refreshCourses = useCallback(() => {
    pendingCourses.current?.abort();
    if (demo || !token) return;
    const controller = new AbortController();
    pendingCourses.current = controller;
    setCoursesLoading(true);
    setCoursesError("");
    loadWithTimeout((signal) => courseApi.list(token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setCourses(data); })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setCoursesError(noteErrorMessage(err));
      })
      .finally(() => { if (!controller.signal.aborted) setCoursesLoading(false); });
  }, [token, demo]);

  useFocusEffect(useCallback(() => {
    refresh();
    return () => pendingLoad.current?.abort();
  }, [refresh]));

  useFocusEffect(useCallback(() => {
    refreshCourses();
    return () => pendingCourses.current?.abort();
  }, [refreshCourses]));

  useEffect(() => {
    if (!loading) onCountChange?.(loadError || demo ? undefined : notes.length);
  }, [loading, loadError, demo, notes.length, onCountChange]);

  useEffect(() => {
    if (expanded) onRead?.();
  }, [expanded, onRead]);

  useEffect(() => {
    if (!compose || !token || demo || disabled || draft || operation.current) return;
    setDraft({ title: "", content: "", course_id: courseId ?? null });
    onComposeHandled?.();
  }, [compose, token, demo, disabled, draft, courseId, onComposeHandled]);

  const isCurrent = useCallback(() => {
    return mounted.current && currentScope.current === scope;
  }, [scope]);

  const showNote = useCallback((id: string) => {
    setExpanded(id);
    setHistoryError("");
    if (token && !demo) {
      void recordLearningOpen("note", id, token).catch(() => {
        if (isCurrent()) setHistoryError("Chưa lưu được mục Tiếp tục học.");
      });
    }
  }, [token, demo, isCurrent]);

  useFocusEffect(useCallback(() => {
    if (!openId) {
      handledOpen.current = null;
      return;
    }
    if (!token || demo || disabled || loading || pendingLoad.current || loadError || handledOpen.current === openId) return;

    handledOpen.current = openId;
    onOpenHandled?.();
    if (notes.some((note) => note.id === openId)) {
      setResumed(openId);
      showNote(openId);
    } else {
      setActionError("Ghi chú này không còn khả dụng.");
    }
  }, [openId, onOpenHandled, token, demo, disabled, loading, loadError, notes, showNote]));

  function courseName(id: string | null) {
    return id ? courses.find((course) => course.id === id)?.title ?? "Môn học đã liên kết" : "Chưa thuộc môn học";
  }

  function edit(note?: Note) {
    if (operation.current || disabled) return;
    const defaultCourse = courseId || (filter !== "all" && filter !== "unassigned" ? filter : null);
    setDraft(note ? { id: note.id, title: note.title, content: note.content, course_id: note.course_id }
      : { title: "", content: "", course_id: defaultCourse });
    setActionError("");
    setNotice("");
  }

  async function save() {
    if (!token || !draft || operation.current || disabled) return;
    const invalid = validateNoteInput(draft);
    if (invalid) {
      setActionError(invalid);
      return;
    }
    operation.current = true;
    setBusy("save");
    setActionError("");
    setNotice("");
    try {
      const saved = draft.id ? await noteApi.update(draft.id, draft, token) : await noteApi.create(draft, token);
      if (!isCurrent()) return;
      const selectedCourse = courseId || (filter !== "all" && filter !== "unassigned" ? filter : null);
      const visible = selectedCourse ? saved.course_id === selectedCourse : filter !== "unassigned" || saved.course_id === null;
      setNotes((old) => {
        const remaining = old.filter((note) => note.id !== saved.id);
        return visible ? [saved, ...remaining] : remaining;
      });
      if (!visible && expanded === saved.id) setExpanded(null);
      setDraft(null);
      setNotice(draft.id ? "Đã cập nhật ghi chú." : "Đã tạo ghi chú.");
      refresh();
    } catch (err) {
      if (isCurrent()) setActionError(noteErrorMessage(err));
    } finally {
      if (isCurrent()) {
        operation.current = false;
        setBusy(null);
      }
    }
  }

  async function remove() {
    if (!token || !pendingDelete || operation.current || disabled) return;
    const target = pendingDelete;
    operation.current = true;
    setBusy("delete");
    setActionError("");
    setNotice("");
    try {
      await noteApi.remove(target.id, token);
      if (!isCurrent()) return;
      setNotes((old) => old.filter((note) => note.id !== target.id));
      if (expanded === target.id) setExpanded(null);
      setPendingDelete(null);
      setNotice("Đã xóa ghi chú.");
      refresh();
    } catch (err) {
      if (isCurrent()) setActionError(noteErrorMessage(err));
    } finally {
      if (isCurrent()) {
        operation.current = false;
        setBusy(null);
      }
    }
  }

  function chooseCourse(value: string) {
    if (picker === "filter") {
      if (value !== filter) {
        pendingLoad.current?.abort();
        setNotes([]);
        setLoadError("");
        setLoading(true);
      }
      setFilter(value);
      setExpanded(null);
      setResumed(null);
      setActionError("");
      setNotice("");
    } else {
      setDraft((old) => old ? { ...old, course_id: value === "unassigned" ? null : value } : old);
    }
    setPicker(null);
  }

  const locked = disabled || busy !== null;
  const items = demo ? (courseId ? [] : sampleNotes.map((note) => ({ ...note, course_id: null, updated_at: "" }))) : notes;
  const search = normalizeSearchText(query);
  const visibleNotes = search ? items.filter((note) => (
    normalizeSearchText(note.title).includes(search) || normalizeSearchText(note.content).includes(search)
  )) : items;
  const resumedNote = visibleNotes.find((note) => note.id === resumed);
  const orderedNotes = resumedNote ? [resumedNote, ...visibleNotes.filter((note) => note.id !== resumed)] : visibleNotes;

  const active = items.find((note) => note.id === expanded);
  const related = active?.course_id ? items.filter((note) => note.course_id === active.course_id && note.id !== active.id) : [];
  const compact = width < 640;
  const gap = embedded ? 10 : compact ? 15 : 20;
  const choices = { courses, loading: coursesLoading, error: coursesError, onRetry: refreshCourses, onSelect: chooseCourse };
  const unassigned = { id: "unassigned", title: "Chưa thuộc môn học" };
  const cancelEdit = () => {
    if (operation.current) return;
    if (picker === "draft") setPicker(null);
    else { setDraft(null); setActionError(""); }
  };
  const cancelDelete = () => {
    if (!operation.current) { setPendingDelete(null); setActionError(""); }
  };
  function openNote(note: Note) {
    if (embedded && courseId && !demo) {
      router.push({ pathname: "/notes", params: { course_id: courseId, open_id: note.id } });
    } else {
      showNote(note.id);
    }
  }
  function noteRow(note: Note, index: number) {
    return (
      <Pressable key={note.id} accessibilityRole="button" accessibilityLabel={"Xem ghi chú " + note.title}
        onPress={() => openNote(note)} disabled={locked}
        style={({ pressed }) => ({
          flexDirection: "row", alignItems: "center", gap: 12, minHeight: 74, paddingVertical: 12,
          borderTopWidth: index ? 1 : 0, borderColor: C.stroke, opacity: pressed ? 0.68 : 1,
        })}>
        <View style={{ width: 44, height: 46, backgroundColor: C.softYellow, borderRadius: 13, alignItems: "center", justifyContent: "center" }}>
          <Icon name="notebook-pen" color="#865209" size={21} />
        </View>
        <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
          <Text numberOfLines={2} style={{ fontWeight: "800" }}>{note.title}</Text>
          <Text numberOfLines={1} style={{ color: C.muted, fontSize: 13 }}>{note.content || "Chưa có nội dung."}</Text>
        </View>
        <Icon name="chevron-right" color={C.muted} size={18} />
      </Pressable>
    );
  }

  return (
    <View style={{ gap }}>
      {!embedded && courseId && !active && <LibraryBack title="Quay lại môn học"
        onPress={() => router.navigate({ pathname: "/course/[id]", params: { id: courseId } })} />}
      {active ? (
        <View style={{ flexDirection: "row", alignItems: "center", gap: 9, justifyContent: "space-between", flexWrap: "wrap" }}>
          <LibraryBack title="Ghi chú" label="Quay lại danh sách ghi chú" onPress={() => setExpanded(null)} />
          {!demo && <View style={{ flexDirection: "row", alignItems: "center", gap: 9 }}>
            <Action title="Sửa" accessibilityLabel="Sửa ghi chú" icon="pen-line" compact secondary onPress={() => edit(active)} disabled={locked} />
            <IconButton name="trash-2" label="Xóa ghi chú" outlined color={C.danger}
              onPress={() => { setPendingDelete(active); setActionError(""); }} disabled={locked} />
          </View>}
        </View>
      ) : (
        <LibraryHeader title="Ghi chú" sub="Lưu lại điều bạn muốn nhớ." embedded={embedded}
          search={{ visible: searchOpen, toggle: () => { setSearchOpen(!searchOpen); setQuery(""); } }}
          action={demo ? undefined : {
            title: "Viết mới", label: embedded ? "Thêm ghi chú" : "Viết ghi chú mới",
            icon: "pen-line", disabled: locked, onPress: () => edit(),
          }} />
      )}
      {demo && <Pill tint={C.softYellow}>Ghi chú minh họa · Đăng nhập để quản lý ghi chú thật</Pill>}
      {!active && (!embedded || searchOpen) && (
        <LibrarySearch placeholder={compact ? "Tìm ghi chú" : "Tìm tiêu đề, nội dung"} value={query} onChangeText={setQuery}
          filter={courseId || demo ? undefined : {
            title: filter === "all" ? "Tất cả môn" : filter === "unassigned" ? unassigned.title : courseName(filter),
            onPress: () => setPicker("filter"), disabled: locked || draft !== null,
          }} />
      )}
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.green }}>{notice}</Text>}
      {!!historyError && <Text accessibilityLiveRegion="polite" style={{ color: C.danger }}>{historyError}</Text>}
      {!!actionError && !draft && !pendingDelete && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
      {loading && !demo && <View style={{ gap: 8 }}>
        <ActivityIndicator color={C.indigo} />
        <Text style={{ color: C.muted }}>Đang tải ghi chú...</Text>
      </View>}
      {!!loadError && !demo && <Card style={{ gap: 10 }}>
        <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
        <Action title="Thử tải lại ghi chú" onPress={refresh} secondary disabled={locked || loading} />
      </Card>}
      {active && !loadError ? (
        <View style={{ flexDirection: width >= 1160 ? "row" : "column", gap, alignItems: "flex-start" }}>
          <Card style={{ gap: 17, ...(width >= 1160 ? { flex: 1 } : { width: "100%" }) }}>
            <Pill tint={C.softYellow}>{courseName(active.course_id)}</Pill>
            <Text accessibilityRole="header" selectable face="heading"
              style={{ fontSize: compact ? 26 : 34, fontWeight: "900" }}>{active.title}</Text>
            <Text selectable style={{ fontSize: 16, lineHeight: 27 }}>{active.content || "Chưa có nội dung."}</Text>
            {!demo && active.course_id && <View style={{ flexDirection: "row", gap: 10, flexWrap: "wrap", marginTop: 8 }}>
              <Action title="Hỏi gia sư theo môn" icon="sparkles"
                onPress={() => router.push({ pathname: "/tutor", params: { course_id: active.course_id! } })} />
              <Action title="Mở môn học" icon="book-open" secondary
                onPress={() => router.navigate({ pathname: "/course/[id]", params: { id: active.course_id! } })} />
              <Action title="Thêm từ ảnh" icon="camera" secondary
                onPress={() => router.push({ pathname: "/tutor", params: { mode: "image", course_id: active.course_id! } })} />
            </View>}
          </Card>
          {!!active.course_id && <Card style={{ gap: 8, width: width >= 1160 ? "33%" : "100%" }}>
            <Label>Cùng môn</Label>
            {related.length ? related.map(noteRow) : <Text style={{ color: C.muted }}>Chưa có ghi chú khác trong môn này.</Text>}
          </Card>}
        </View>
      ) : (!loading || demo) && !loadError && (
        !orderedNotes.length ? (
          <View style={{ paddingVertical: 12 }}>
            <Text style={{ color: C.muted }}>{search ? "Không tìm thấy ghi chú phù hợp." : "Chưa có ghi chú trong danh sách này."}</Text>
          </View>
        ) : embedded ? (
          <View>{orderedNotes.map(noteRow)}</View>
        ) : (
          <LibraryGrid count={orderedNotes.length}>{(itemWidth, narrow) => orderedNotes.map((note, index) => {
            const month = new Date(note.updated_at).getMonth() + 1;
            const single = !narrow && orderedNotes.length === 1;
            return (
              <Pressable key={note.id} accessibilityRole="button" accessibilityLabel={"Xem ghi chú " + note.title}
                onPress={() => openNote(note)} disabled={locked}
                style={({ pressed }) => ({
                  width: itemWidth, backgroundColor: [C.softYellow, C.lavender, C.softPeach, C.softMint][index % 4],
                  borderRadius: 21, minHeight: narrow ? 157 : single ? 140 : 183,
                  flexDirection: single ? "row" : "column", gap: single ? 24 : 10, padding: narrow ? 17 : 20,
                  borderWidth: 1, borderColor: pressed ? C.indigo : "transparent",
                })}>
                <View style={{ flex: single ? 1 : undefined, minWidth: 0, gap: 8 }}>
                  <View style={{ flexDirection: "row", gap: 12, alignItems: "center", justifyContent: "space-between" }}>
                    <View style={{ flexShrink: 1, borderRadius: 24, paddingHorizontal: 11, paddingVertical: 6, backgroundColor: C.white }}>
                      <Text numberOfLines={1} style={{ fontSize: 12, fontWeight: "800" }}>{courseName(note.course_id)}</Text>
                    </View>
                    {!single && <Icon name="arrow-up-right" color={C.ink} size={19} />}
                  </View>
                  <Text face="heading" numberOfLines={2} style={{ fontWeight: "800", fontSize: single ? 24 : 20 }}>{note.title}</Text>
                  <Text numberOfLines={3} style={{ lineHeight: 23 }}>{note.content || "Chưa có nội dung."}</Text>
                </View>
                <View style={single ? { alignItems: "flex-end", justifyContent: "space-between", gap: 14 } : { marginTop: "auto" }}>
                  <Text style={{ color: C.muted, fontSize: 12, fontWeight: "700" }}>
                    {month ? "Tháng " + month + " · " : ""}{Array.from(note.content).length} ký tự
                  </Text>
                  {single && <View style={{
                    flexDirection: "row", gap: 8, minHeight: 44, alignItems: "center",
                    backgroundColor: C.white, paddingHorizontal: 14, borderRadius: 14,
                  }}>
                    <Text style={{ fontSize: 14, color: C.indigo, fontWeight: "800" }}>Đọc ghi chú</Text>
                    <Icon name="arrow-up-right" color={C.indigo} size={17} />
                  </View>}
                </View>
              </Pressable>
            );
          })}</LibraryGrid>
        )
      )}

      <CoursePicker visible={picker === "filter"} title="Lọc ghi chú" {...choices} selectedId={filter}
        options={[{ id: "all", title: "Tất cả ghi chú" }, unassigned]} onClose={() => setPicker(null)} />
      {draft && !demo && (
        <Sheet title={picker === "draft" ? "Chọn môn học cho ghi chú" : draft.id ? "Chỉnh sửa ghi chú" : "Viết ghi chú"}
          onClose={cancelEdit}>
          {picker === "draft" ? <>
            <CourseChoices {...choices} options={[unassigned]} selectedId={draft.course_id ?? "unassigned"} />
            <Action title="Quay lại" onPress={cancelEdit} secondary />
          </> : <>
            <Field label="Tiêu đề * (tối đa 160 ký tự)" placeholder="Tiêu đề ghi chú" value={draft.title}
              onChangeText={(title) => setDraft((old) => old ? { ...old, title } : old)} editable={!locked} />
            <Field label="Nội dung (tối đa 100.000 ký tự)" placeholder="Viết điều bạn muốn nhớ..." value={draft.content}
              onChangeText={(content) => setDraft((old) => old ? { ...old, content } : old)} multiline editable={!locked} />
            <Action title={"Môn học: " + courseName(draft.course_id)} icon="book-open" onPress={() => setPicker("draft")} secondary disabled={locked} />
            {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={busy === "save" ? "Đang lưu..." : "Lưu ghi chú"} icon="check" onPress={save} disabled={locked} />
              <Action title="Hủy" accessibilityLabel="Hủy chỉnh sửa" onPress={cancelEdit} secondary disabled={locked} />
            </View>
          </>}
        </Sheet>
      )}
      {pendingDelete && !demo && <Sheet title="Xác nhận xóa ghi chú?" onClose={cancelDelete}>
        <Text style={{ fontWeight: "800" }}>{pendingDelete.title}</Text>
        <Text>Ghi chú sẽ bị xóa vĩnh viễn. Môn học và tài liệu được giữ nguyên.</Text>
        {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
        <Action title={busy === "delete" ? "Đang xóa..." : "Xác nhận xóa ghi chú"} icon="trash-2" tone="danger" onPress={remove} disabled={locked} />
        <Action title="Hủy xóa" onPress={cancelDelete} secondary disabled={locked} />
      </Sheet>}
    </View>
  );
}
