import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusEffect } from "expo-router";
import { ActivityIndicator, Modal, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { Action, Card, Field, Label, Pill } from "./ui";
import { C } from "../theme/tokens";
import { sampleNotes } from "../data/demo";
import { useAuth } from "../lib/auth";
import { ApiError, type Course, type Note } from "../lib/api";
import { courseApi } from "../lib/courses";
import { noteApi, noteErrorMessage, validateNoteInput, type NoteInput } from "../lib/notes";

type Draft = NoteInput & { id?: string };

export function NotePanel({ courseId, disabled = false }: { courseId?: string; disabled?: boolean }) {
  const { token, demo } = useAuth();
  const { width, height } = useWindowDimensions();
  const [notes, setNotes] = useState<Note[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(!demo);
  const [coursesLoading, setCoursesLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [coursesError, setCoursesError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState<"save" | "delete" | null>(null);
  const [pendingDelete, setPendingDelete] = useState<Note | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [picker, setPicker] = useState<"filter" | "draft" | null>(null);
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
    setDraft(null);
    setPendingDelete(null);
    setExpanded(null);
    setPicker(null);
    setLoadError("");
    setCoursesError("");
    setCoursesLoading(false);
    setActionError("");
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
    noteApi.list(token, { courseId: selectedCourse, unassigned: !selectedCourse && filter === "unassigned" }, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setNotes(data); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(noteErrorMessage(err));
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) setNotes([]);
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
  }, [token, demo, courseId, filter]);

  const refreshCourses = useCallback(() => {
    pendingCourses.current?.abort();
    if (demo || !token) return;
    const controller = new AbortController();
    pendingCourses.current = controller;
    setCoursesLoading(true);
    setCoursesError("");
    courseApi.list(token, controller.signal)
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

  function isCurrent() {
    return mounted.current && currentScope.current === scope;
  }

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
      setActionError("");
      setNotice("");
    } else {
      setDraft((old) => old ? { ...old, course_id: value === "unassigned" ? null : value } : old);
    }
    setPicker(null);
  }

  const locked = disabled || busy !== null;
  const visibleNotes = demo ? (courseId ? [] : sampleNotes.map((note) => ({ ...note, course_id: null, updated_at: "" }))) : notes;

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
      {!!notice && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo }}>{notice}</Text>}
      {!!actionError && !draft && !pendingDelete && <Text accessibilityRole="alert" style={{ color: C.danger }}>{actionError}</Text>}
      {loading && !demo && <View style={{ gap: 8 }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang tải ghi chú...</Text></View>}
      {!!loadError && !demo && <Card style={{ gap: 10 }}><Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text><Action title="Thử tải lại ghi chú" onPress={refresh} secondary disabled={locked || loading} /></Card>}
      {!demo && !loading && !loadError && !notes.length && <Card><Text style={{ color: C.muted }}>Chưa có ghi chú trong danh sách này. Hãy tạo ghi chú đầu tiên của bạn.</Text></Card>}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 14 }}>
        {visibleNotes.map((note, index) => (
          <Card key={note.id} tint={[C.softPeach, C.softMint, C.softYellow, C.lavender][index % 4]} style={{ width: expanded === note.id ? "100%" : width > 1000 ? "30%" : width > 650 ? "47%" : "100%", flexGrow: 1, minHeight: 155, gap: 12 }}>
            <Text selectable style={{ color: C.ink, fontSize: 19, fontWeight: "900" }}>{note.title}</Text>
            <Text selectable numberOfLines={expanded === note.id ? undefined : 3} style={{ color: C.ink, lineHeight: 22 }}>{note.content || "Chưa có nội dung."}</Text>
            <Text style={{ color: C.muted, fontSize: 12 }}>{courseName(note.course_id)}</Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={expanded === note.id ? "Thu gọn" : "Xem ghi chú"} onPress={() => setExpanded(expanded === note.id ? null : note.id)} secondary />
              {!demo && <>
                <Action title="Sửa ghi chú" onPress={() => edit(note)} secondary disabled={locked || draft !== null} />
                <Action title="Xóa ghi chú" onPress={() => { setPendingDelete(note); setActionError(""); }} secondary disabled={locked || draft !== null} />
              </>}
            </View>
          </Card>
        ))}
      </View>
      <Modal visible={picker !== null} transparent animationType="fade" onRequestClose={() => setPicker(null)}>
        <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
          <Card style={{ width: "100%", maxWidth: 480, gap: 12 }}>
            <Label>{picker === "filter" ? "Lọc ghi chú" : "Chọn môn học cho ghi chú"}</Label>
            {coursesLoading && <ActivityIndicator color={C.indigo} />}
            {!!coursesError && <><Text accessibilityRole="alert" style={{ color: C.danger }}>{coursesError}</Text><Action title="Thử tải lại môn học" onPress={refreshCourses} secondary disabled={coursesLoading} /></>}
            <ScrollView style={{ maxHeight: height * 0.45 }} contentContainerStyle={{ gap: 10 }}>
              {picker === "filter" && <Action title="Tất cả ghi chú" onPress={() => chooseCourse("all")} secondary />}
              <Action title="Chưa thuộc môn học" onPress={() => chooseCourse("unassigned")} secondary />
              {courses.map((course) => <Action key={course.id} title={course.title} onPress={() => chooseCourse(course.id)} secondary />)}
              {!coursesLoading && !coursesError && !courses.length && <Text style={{ color: C.muted }}>Chưa có môn học nào.</Text>}
            </ScrollView>
            <Action title="Đóng danh sách môn học" onPress={() => setPicker(null)} secondary />
          </Card>
        </View>
      </Modal>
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
