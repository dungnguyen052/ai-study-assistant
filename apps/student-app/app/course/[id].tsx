import { useFocusEffect, useLocalSearchParams, useRouter, type Href } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { Shell } from "../../src/components/shell";
import { Action, Card, Heading, Label, Pill } from "../../src/components/ui";
import { CourseForm } from "../../src/components/course-form";
import { DocumentPanel } from "../../src/components/document-panel";
import { NotePanel } from "../../src/components/note-panel";
import { C } from "../../src/theme/tokens";
import { sampleCourses } from "../../src/data/demo";
import { useAuth } from "../../src/lib/auth";
import { ApiError, type Course } from "../../src/lib/api";
import { courseApi, courseErrorMessage, type CourseInput } from "../../src/lib/courses";

export default function CourseSpace() {
  const { id } = useLocalSearchParams<{ id: string }>();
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
    courseApi.get(id, token, controller.signal)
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

  return (
    <Shell>
      <Pressable accessibilityRole="button" onPress={() => router.navigate("/courses")} disabled={deleting} style={{ marginBottom: 18 }}>
        <Text style={{ color: C.indigo, fontWeight: "800" }}>← Môn học của tôi</Text>
      </Pressable>
      <Heading sub="Một nơi để bắt đầu, lưu giữ và tiếp tục hành trình học.">
        {course?.title ?? (loading ? "Đang tải môn học..." : "Chi tiết môn học")}
      </Heading>
      {demo && <Pill tint={C.softYellow}>Môn học minh họa · Đăng nhập để quản lý môn thật</Pill>}
      {!demo && loading && (
        <View style={{ gap: 8, marginBottom: 16 }}>
          <ActivityIndicator color={C.indigo} />
          <Text style={{ color: C.muted }}>Đang tải thông tin môn học...</Text>
        </View>
      )}
      {!demo && !!loadError && (
        <Card style={{ gap: 12, marginBottom: 16 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text>
          <Action title="Thử tải lại" onPress={refresh} secondary disabled={loading} />
        </Card>
      )}
      {!course && !loading && !loadError && (
        <Card style={{ marginTop: 16 }}>
          <Text style={{ color: C.muted }}>Môn học không tồn tại hoặc bạn không có quyền truy cập.</Text>
        </Card>
      )}
      {course && (
        <>
          <Card style={{ gap: 12, marginTop: 16, marginBottom: 16 }}>
            <Label>Thông tin môn học</Label>
            <Text style={{ color: C.ink }}>Lĩnh vực: {course.subject || "Cá nhân"}</Text>
            <Text style={{ color: C.muted, lineHeight: 22 }}>
              {"description" in course && course.description ? course.description : "Chưa có mô tả."}
            </Text>
            {!demo && !editing && !confirmDelete && (
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
                <Action title="Chỉnh sửa môn học" onPress={() => { setEditing(true); setSuccess(""); }} disabled={loading} />
                <Action title="Xóa môn học" onPress={() => { setConfirmDelete(true); setDeleteError(""); setSuccess(""); }} secondary disabled={loading} />
              </View>
            )}
          </Card>
          {!!success && <Text accessibilityLiveRegion="polite" style={{ color: C.indigo, marginBottom: 16 }}>{success}</Text>}
          {editing && !demo && liveCourse && (
            <CourseForm initialValue={liveCourse} onSave={save} onCancel={() => setEditing(false)} />
          )}
          {confirmDelete && !demo && (
            <Card tint={C.softPeach} style={{ gap: 12, marginBottom: 16 }}>
              <Label>Xác nhận xóa “{course.title}”?</Label>
              <Text style={{ color: C.ink, lineHeight: 22 }}>
                Môn học sẽ bị xóa và không thể khôi phục. Tài liệu, tệp đã tải lên và ghi chú vẫn được giữ trong Thư viện và Ghi chú, nhưng sẽ không còn liên kết với môn học này.
              </Text>
              {!!deleteError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{deleteError}</Text>}
              <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
                <Action title={deleting ? "Đang xóa..." : "Xác nhận xóa môn học"} onPress={remove} disabled={deleting} />
                <Action title="Hủy xóa" onPress={() => setConfirmDelete(false)} secondary disabled={deleting} />
              </View>
            </Card>
          )}
          <DocumentPanel key={id} courseId={id} disabled={deleting} />
          <NotePanel key={`notes:${id}`} courseId={id} disabled={deleting} />
          <Card tint={C.softPeach} style={{ minHeight: 155, marginTop: 19, marginBottom: 19, justifyContent: "space-between" }}>
            <Pill tint={C.white}>KHU VƯỜN KIẾN THỨC</Pill>
            <Text style={{ fontWeight: "900", color: C.ink, fontSize: 21 }}>“Đi từng bước nhỏ, rồi bạn sẽ đi rất xa.”</Text>
            <Text style={{ fontSize: 24, alignSelf: "flex-end" }}>🌱 📖</Text>
          </Card>
          <Label>Góc học tập</Label>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12, marginTop: 16 }}>
            {[
              { title: "Tài liệu", desc: "Tải lên và sắp xếp", path: "/documents", bg: "#E7ECFF", sign: "▣" },
              { title: "Ghi chú", desc: "Lưu điều quan trọng", path: "/notes", bg: "#E6F5E9", sign: "✎" },
              { title: "Luyện tập", desc: "Một chút thử thách", path: "/practice", bg: "#FFF0CD", sign: "◈" },
              { title: "Trợ lý AI", desc: "Sẽ phát triển ở giai đoạn AI", path: "/tutor", bg: "#F9E2DC", sign: "✧" },
            ].map((item) => (
              <Pressable key={item.title} accessibilityRole="button" disabled={deleting} onPress={() => router.push(!demo && (item.path === "/documents" || item.path === "/notes") ? { pathname: item.path, params: { course_id: id } } : item.path as Href)} style={{ width: "47%", flexGrow: 1, backgroundColor: item.bg, padding: 18, borderRadius: 17, minHeight: 118, justifyContent: "space-between" }}>
                <Text style={{ fontSize: 29, color: C.indigo }}>{item.sign}</Text>
                <View>
                  <Text style={{ color: C.ink, fontSize: 16, fontWeight: "900" }}>{item.title} ↗</Text>
                  <Text style={{ color: C.muted, fontSize: 11, marginTop: 4 }}>{item.desc}</Text>
                </View>
              </Pressable>
            ))}
          </View>
        </>
      )}
    </Shell>
  );
}
