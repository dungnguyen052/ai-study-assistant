import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useFocusEffect } from "expo-router";
import { ActivityIndicator, Modal, Text, View, useWindowDimensions } from "react-native";
import { CoursePicker } from "./course-picker";
import { Action, Card, Field, Label, Pill } from "./ui";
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

export function NotePanel({ courseId, disabled = false, openId, onOpenHandled }: {
  courseId?: string;
  disabled?: boolean;
  openId?: string;
  onOpenHandled?: () => void;
}) {
  const { token, demo } = useAuth();
  const { width } = useWindowDimensions();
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

  return (
    <View style={{ gap: 12, marginTop: 20 }}>
      <Label>{courseId ? "Ghi chú của môn học" : "Ghi chú cá nhân"}</Label>
      {demo ? <Pill tint={C.softYellow}>Ghi chú minh họa · Đăng nhập để quản lý ghi chú thật</Pill> : (
        <View style={{ gap: 10 }}>
          {!courseId && <Action title={`Bộ lọc: ${filter === "all" ? "Tất cả ghi chú" : filter === "unassigned" ? "Chưa thuộc môn học" : courseName(filter)}`} onPress={() => setPicker("filter")} secondary disabled={locked || draft !== null} />}
          {!draft && <Action title="+ Viết ghi chú mới" onPress={() => edit()} disabled={locked} />}
        </View>
      )}
      {draft && !demo && (
        <Card style={{ gap: 12 }}>
          <Label>{draft.id ? "Chỉnh sửa ghi chú" : "Tạo ghi chú"}</Label>
          <Text style={{ color: C.ink }}>Tiêu đề * (tối đa 160 ký tự)</Text>
          <Field placeholder="Tiêu đề ghi chú" value={draft.title} onChangeText={(title) => setDraft((old) => old ? { ...old, title } : old)} editable={!locked} />
          <Text style={{ color: C.ink }}>Nội dung (tối đa 100.000 ký tự)</Text>
          <Field placeholder="Viết điều bạn muốn nhớ..." value={draft.content} onChangeText={(content) => setDraft((old) => old ? { ...old, content } : old)} multiline editable={!locked} />
          <Action title={`Môn học: ${courseName(draft.course_id)}`} onPress={() => setPicker("draft")} secondary disabled={locked} />
          {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
            <Action title={busy === "save" ? "Đang lưu..." : "Lưu ghi chú"} onPress={save} disabled={locked} />
            <Action title="Hủy chỉnh sửa" onPress={() => { setDraft(null); setActionError(""); }} secondary disabled={locked} />
          </View>
        </Card>
      )}
      <Field placeholder="Tìm theo tiêu đề hoặc nội dung" value={query} onChangeText={setQuery} />
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo }}>{notice}</Text>}
      {!!historyError && <Text accessibilityLiveRegion="polite" style={{ color: C.danger }}>{historyError}</Text>}
      {!!actionError && !draft && !pendingDelete && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
      {loading && !demo && <View style={{ gap: 8 }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang tải ghi chú...</Text></View>}
      {!!loadError && !demo && <Card style={{ gap: 10 }}><Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text><Action title="Thử tải lại ghi chú" onPress={refresh} secondary disabled={locked || loading} /></Card>}
      {(!loading || demo) && !loadError && visibleNotes.length === 0 && (
        <Card><Text style={{ color: C.muted }}>{search ? "Không tìm thấy ghi chú phù hợp." : "Chưa có ghi chú trong danh sách này."}</Text></Card>
      )}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 14 }}>
        {(!loading || demo) && !loadError && orderedNotes.map((note, index) => (
          <Card key={note.id} tint={[C.softPeach, C.softMint, C.softYellow, C.lavender][index % 4]} style={{ width: expanded === note.id ? "100%" : width > 1000 ? "30%" : width > 650 ? "47%" : "100%", flexGrow: 1, minHeight: 155, gap: 12 }}>
            <Text selectable style={{ color: C.ink, fontSize: 19, fontWeight: "900" }}>{note.title}</Text>
            <Text selectable numberOfLines={expanded === note.id ? undefined : 3} style={{ color: C.ink, lineHeight: 22 }}>{note.content || "Chưa có nội dung."}</Text>
            {note.course_id && !courseId ? (
              <Link href={{ pathname: "/course/[id]", params: { id: note.course_id } }} accessibilityLabel={`Mở môn học ${courseName(note.course_id)}`} style={{ alignSelf: "flex-start", color: C.indigo, fontSize: 12, fontWeight: "700" }}>
                {courseName(note.course_id)} →
              </Link>
            ) : <Text style={{ color: C.muted, fontSize: 12 }}>{courseName(note.course_id)}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={expanded === note.id ? "Thu gọn" : "Xem ghi chú"} onPress={() => {
                if (expanded === note.id) setExpanded(null);
                else showNote(note.id);
              }} secondary />
              {!demo && <>
                <Action title="Sửa ghi chú" onPress={() => edit(note)} secondary disabled={locked || draft !== null} />
                <Action title="Xóa ghi chú" onPress={() => { setPendingDelete(note); setActionError(""); }} secondary disabled={locked || draft !== null} />
              </>}
            </View>
          </Card>
        ))}
      </View>
      <CoursePicker
        visible={picker !== null}
        title={picker === "filter" ? "Lọc ghi chú" : "Chọn môn học cho ghi chú"}
        courses={courses}
        options={[
          ...(picker === "filter" ? [{ id: "all", title: "Tất cả ghi chú" }] : []),
          { id: "unassigned", title: "Chưa thuộc môn học" },
        ]}
        loading={coursesLoading}
        error={coursesError}
        onRetry={refreshCourses}
        onSelect={chooseCourse}
        onClose={() => setPicker(null)}
      />
      <Modal visible={pendingDelete !== null} transparent animationType="fade" onRequestClose={() => { if (!operation.current) setPendingDelete(null); }}>
        <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
          <Card style={{ width: "100%", maxWidth: 480, gap: 14 }}>
            <Label>Xác nhận xóa ghi chú?</Label>
            <Text style={{ color: C.ink, fontWeight: "700" }}>{pendingDelete?.title}</Text>
            <Text style={{ color: C.ink, lineHeight: 22 }}>Ghi chú sẽ bị xóa vĩnh viễn. Môn học và tài liệu được giữ nguyên.</Text>
            {!!actionError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={busy === "delete" ? "Đang xóa..." : "Xác nhận xóa ghi chú"} onPress={remove} disabled={locked} />
              <Action title="Hủy xóa" onPress={() => { setPendingDelete(null); setActionError(""); }} secondary disabled={locked} />
            </View>
          </Card>
        </View>
      </Modal>
    </View>
  );
}
