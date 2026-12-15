import { useFocusEffect, useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, ScrollView, View, useWindowDimensions } from "react-native";
import { Shell } from "../../src/components/shell";
import { Action, Card, CourseArt, Illustration, Label, Pill, Sheet, Text, courseTint } from "../../src/components/ui";
import { LibraryBack } from "../../src/components/course-picker";
import { CourseFormFields } from "../../src/components/course-form";
import { DocumentPanel } from "../../src/components/document-panel";
import { NotePanel } from "../../src/components/note-panel";
import { StudyTaskPanel } from "../../src/components/study-task-panel";
import { C } from "../../src/theme/tokens";
import { sampleCourses } from "../../src/data/demo";
import { useAuth } from "../../src/lib/auth";
import { ApiError, type Course } from "../../src/lib/api";
import { courseApi, courseErrorMessage, type CourseInput } from "../../src/lib/courses";
import { loadWithTimeout } from "../../src/lib/load";

export default function CourseSpace() {
  const { id, art } = useLocalSearchParams<{ id: string; art?: string }>();
  const artIndex = art === "1" || art === "2" ? Number(art) : 0;
  const { width } = useWindowDimensions();
  const compact = width < 660;
  const wide = width >= 1160;
  const scroll = useRef<ScrollView>(null);
  const positions = useRef({ page: 0, group: 0, documents: 0, notes: 0 });
  const [managing, setManaging] = useState(false);
  const [documentCount, setDocumentCount] = useState<number>();
  const [noteCount, setNoteCount] = useState<number>();
  const { demo, token } = useAuth();
  const router = useRouter();
  const [liveCourse, setLiveCourse] = useState<Course | null>(null);
  const [loading, setLoading] = useState(!demo);
  const [loadError, setLoadError] = useState("");
  const [editing, setEditing] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [success, setSuccess] = useState("");
  const pendingLoad = useRef<AbortController | null>(null);
  const deletingRef = useRef(false);
  const submitting = useRef(false);
  const mounted = useRef(true);
  const focused = useRef(false);
  const formOpen = useRef(false);
  formOpen.current = editing || confirmDelete;
  const identity = useRef({ token, id });
  identity.current = { token, id };
  const lastFocusIdentity = useRef<{ token: string | null; id: string } | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  useEffect(() => {
    setLiveCourse(null);
    setManaging(false);
    setDocumentCount(undefined);
    setNoteCount(undefined);
    setEditing(false);
    setConfirmDelete(false);
    setLoadError("");
    setDeleteError("");
    setSuccess("");
    setDeleting(false);
    deletingRef.current = false;
  }, [token, id, demo]);

  const refresh = useCallback(() => {
    pendingLoad.current?.abort();
    if (demo || !token || !id) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    pendingLoad.current = controller;
    setLoading(true);
    setLoadError("");
    loadWithTimeout((signal) => courseApi.get(id, token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setLiveCourse(data); })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(courseErrorMessage(err));
        if (err instanceof ApiError && [401, 403, 404].includes(err.status)) {
          setLiveCourse(null);
        }
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
  }, [token, id, demo]);

  useFocusEffect(useCallback(() => {
    focused.current = true;
    const previous = lastFocusIdentity.current;
    lastFocusIdentity.current = { token, id };
    if (previous?.token !== token || previous?.id !== id || !formOpen.current) refresh();
    return () => {
      focused.current = false;
      pendingLoad.current?.abort();
    };
  }, [refresh, token, id]));

  function isCurrent() {
    return mounted.current && identity.current.token === token && identity.current.id === id;
  }

  async function save(input: CourseInput) {
    if (!token) throw new Error("Vui lòng đăng nhập để sửa môn học.");
    pendingLoad.current?.abort();
    setLoading(false);
    const updated = await courseApi.update(id, input, token);
    if (!isCurrent()) return;
    setLiveCourse(updated);
    setEditing(false);
    setLoadError("");
    setSuccess("Đã cập nhật môn học.");
  }

  async function remove() {
    if (!token || deletingRef.current) return;
    deletingRef.current = true;
    setDeleting(true);
    setDeleteError("");
    pendingLoad.current?.abort();
    setLoading(false);
    try {
      await courseApi.remove(id, token);
      if (isCurrent()) {
        setConfirmDelete(false);
        setLiveCourse(null);
        if (focused.current) router.replace("/courses");
      }
    } catch (err) {
      if (isCurrent()) setDeleteError(courseErrorMessage(err));
    } finally {
      if (isCurrent()) {
        deletingRef.current = false;
        setDeleting(false);
      }
    }
  }

  const course = demo
    ? sampleCourses.find((item) => item.id === id)
    : liveCourse;

  function jumpTo(section: "documents" | "notes") {
    const offsets = positions.current;
    scroll.current?.scrollTo({ y: Math.max(0, offsets.page + offsets.group + offsets[section] - 12), animated: true });
  }

  const actions = !demo && (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10, marginTop: 5 }}>
      <Action title="Luyện tập" accessibilityLabel="Luyện tập môn này" icon="list-checks" compact={compact}
        onPress={() => router.push({ pathname: "/practice", params: { course_id: id } })} disabled={loading || deleting} />
      <Action title="Quản lý" accessibilityLabel="Quản lý môn học" icon="settings-2" compact={compact} secondary
        onPress={() => { setManaging(true); setSuccess(""); }} disabled={loading || deleting} />
    </View>
  );

  return (
    <Shell scrollRef={scroll}>
      <View onLayout={(event) => { positions.current.page = event.nativeEvent.layout.y; }}
        style={{ gap: compact ? 15 : 20 }}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap" }}>
          <LibraryBack title="Môn học" onPress={() => router.navigate("/courses")} disabled={deleting} />
          {course && <View style={{ flexDirection: "row", gap: compact ? 7 : 16 }}>
            <Action title="Tài liệu" accessibilityLabel="Đến mục tài liệu" icon="file-text" compact tone="quiet" onPress={() => jumpTo("documents")} />
            <Action title="Ghi chú" accessibilityLabel="Đến mục ghi chú" icon="notebook-pen" compact tone="quiet" onPress={() => jumpTo("notes")} />
          </View>}
        </View>
        {demo && <Pill tint={C.softYellow}>Môn học minh họa · Đăng nhập để quản lý môn thật</Pill>}
        {!demo && loading && <View style={{ gap: 8 }}>
          <ActivityIndicator color={C.indigo} />
          <Text style={{ color: C.muted }}>Đang tải thông tin môn học...</Text>
        </View>}
        {!demo && !!loadError && <Card style={{ gap: 12 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
          <Action title="Thử tải lại" onPress={refresh} secondary disabled={loading} />
        </Card>}
        {!course && !loading && !loadError && (
          <Card><Text style={{ color: C.muted }}>Môn học không tồn tại hoặc bạn không có quyền truy cập.</Text></Card>
        )}
        {course && <>
          <Card tint={courseTint(artIndex)} style={{ borderWidth: 0, padding: compact ? 16 : 0, gap: 8, overflow: "hidden" }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <View style={{ flex: 1, gap: 6, padding: compact ? 0 : 25 }}>
                <Text accessibilityRole="header" face="heading" style={{ fontSize: compact ? 25 : 33, fontWeight: "900" }}>
                  {course.title}
                </Text>
                <Text style={{ color: C.ink, fontSize: compact ? 13 : 15 }}>
                  {documentCount != null && noteCount != null && !demo
                    ? documentCount + " tài liệu · " + noteCount + " ghi chú"
                    : course.subject || "Cá nhân"}
                </Text>
                {!compact && actions}
              </View>
              <View style={{ width: compact ? "38%" : "37%", maxWidth: 390 }}>
                <CourseArt index={artIndex} height={compact ? 96 : 176} />
              </View>
            </View>
            {compact && actions}
          </Card>
          {!!success && <Text accessibilityLiveRegion="polite" style={{ color: C.green }}>{success}</Text>}
          {(managing || confirmDelete || editing) && !demo && liveCourse && (
            <Sheet title={editing ? "Chỉnh sửa môn học" : confirmDelete ? "Xác nhận xóa môn học?" : "Quản lý môn học"}
              onClose={() => {
                if (deletingRef.current || submitting.current) return;
                setEditing(false);
                setManaging(false);
                setConfirmDelete(false);
              }}>
              {editing ? (
                <CourseFormFields initialValue={liveCourse} submitting={submitting} onSave={save} onCancel={() => setEditing(false)} />
              ) : <>
                <Text style={{ fontWeight: "800", fontSize: 17 }}>{course.title}</Text>
                {confirmDelete ? <>
                  <Text>Môn học sẽ bị xóa vĩnh viễn. Tài liệu, ghi chú, nhiệm vụ và bộ câu hỏi được giữ lại và bỏ liên kết môn. Lịch sử luyện tập vẫn giữ thông tin lúc làm bài.</Text>
                  {!!deleteError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{deleteError}</Text>}
                  <Action title={deleting ? "Đang xóa..." : "Xác nhận xóa môn học"} icon="trash-2" tone="danger"
                    onPress={remove} disabled={deleting} />
                  <Action title="Hủy xóa" onPress={() => setConfirmDelete(false)} secondary disabled={deleting} />
                </> : <>
                  <Text>Lĩnh vực: {course.subject || "Cá nhân"}</Text>
                  <Text style={{ color: C.muted }}>{liveCourse?.description || "Chưa có mô tả."}</Text>
                  <Action title="Chỉnh sửa môn học" icon="pen-line" onPress={() => { setManaging(false); setEditing(true); }} disabled={loading} />
                  <Action title="Xóa môn học" icon="trash-2" tone="danger"
                    onPress={() => { setManaging(false); setConfirmDelete(true); setDeleteError(""); }} disabled={loading} />
                </>}
              </>}
            </Sheet>
          )}
          <View onLayout={(event) => { positions.current.group = event.nativeEvent.layout.y; }}
            style={{ flexDirection: wide ? "row" : "column", gap: compact ? 15 : 20, alignItems: "flex-start" }}>
            <View style={{ gap: compact ? 15 : 20, ...(wide ? { flex: 1 } : { width: "100%" }) }}>
              <View onLayout={(event) => { positions.current.documents = event.nativeEvent.layout.y; }}>
                <Card>
                  <DocumentPanel key={id} embedded courseId={id} courseTitle={course.title} disabled={deleting}
                    onCountChange={setDocumentCount} />
                </Card>
              </View>
              <View onLayout={(event) => { positions.current.notes = event.nativeEvent.layout.y; }}>
                <Card>
                  <NotePanel key={"notes:" + id} embedded courseId={id} disabled={deleting} onCountChange={setNoteCount} />
                </Card>
              </View>
            </View>
            {!demo && <View style={{ gap: compact ? 15 : 20, width: wide ? "35%" : "100%" }}>
              <StudyTaskPanel key={"tasks:" + id} courseId={id} disabled={deleting}
                courses={{ status: "ready", data: [course] }} onRetryCourses={refresh} />
              <Card tint={C.lavender} style={{ gap: 10, overflow: "hidden", borderWidth: 0, minHeight: 159 }}>
                <View pointerEvents="none" style={{ position: "absolute", bottom: 6, right: 3 }}>
                  <Illustration name="hello" width={width < 375 ? 108 : 145} height={width < 375 ? 87 : 116} />
                </View>
                <View style={{ alignItems: "flex-start", gap: 8, paddingRight: width < 375 ? 85 : 114 }}>
                  <Label>Cần gợi ý?</Label>
                  <Text style={{ fontSize: 14 }}>Ôn bài cùng Gia sư AI.</Text>
                  <Action title="Hỏi gia sư" icon="sparkles" compact disabled={deleting}
                    onPress={() => router.push({ pathname: "/tutor", params: { course_id: id } })} />
                  <Action title="Đọc ảnh bài tập" icon="camera" compact secondary disabled={deleting}
                    onPress={() => router.push({ pathname: "/tutor", params: { mode: "image", course_id: id } })} />
                </View>
              </Card>
            </View>}
          </View>
        </>}
      </View>
    </Shell>
  );
}
