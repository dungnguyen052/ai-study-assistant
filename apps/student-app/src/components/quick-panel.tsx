import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, View } from "react-native";
import type { Href } from "expo-router";
import { sampleCourses, sampleDocs, sampleNotes } from "../data/demo";
import { useAuth } from "../lib/auth";
import { courseApi } from "../lib/courses";
import { documentApi } from "../lib/documents";
import { noteApi } from "../lib/notes";
import { formatStudyTaskDate, getLocalDateKey, studyTaskApi } from "../lib/study-tasks";
import { loadWithTimeout } from "../lib/load";
import { C } from "../theme/tokens";
import { Action, Field, Icon, Sheet, Text } from "./ui";

type Destination = { path: Href; icon: string; label: string; detail?: string };

export function DestinationRow({ item, navigate }: { item: Destination; navigate: (path: Href) => void }) {
  return <Pressable accessibilityRole="button" accessibilityLabel={item.label} onPress={() => navigate(item.path)}
    style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 13, paddingVertical: 7, minHeight: 52, opacity: pressed ? 0.65 : 1 })}>
    <View style={{ backgroundColor: C.mist, padding: 10, borderRadius: 14 }}>
      <Icon name={item.icon} color={C.indigo} size={21} />
    </View>
    <View style={{ flex: 1, minWidth: 0 }}>
      <Text style={{ fontWeight: "800" }}>{item.label}</Text>
      {!!item.detail && <Text style={{ fontSize: 13, color: C.muted }}>{item.detail}</Text>}
    </View>
    <Icon name="chevron-right" color={C.muted} />
  </Pressable>;
}

// Fetch only when the user opens the panel. Keep neither the index nor a
// query around after it closes or after an account change.
async function getDestinations(token: string | null, tasks: boolean, signal: AbortSignal): Promise<Destination[]> {
  if (tasks) {
    if (!token) return [];
    const today = getLocalDateKey();
    const page = await studyTaskApi.list(token, { completed: false, today }, signal);
    return page.items.map(task => ({
      label: task.title, icon: "clock-3",
      detail: task.deadline === today ? "Hôm nay" : formatStudyTaskDate(task.deadline) || "Chưa hẹn ngày",
      path: task.course_id ? { pathname: "/course/[id]", params: { id: task.course_id } } : "/",
    }));
  }
  const [courses, documents, notes] = token ? await Promise.all([
    courseApi.list(token, signal), documentApi.list(token, undefined, signal), noteApi.list(token, undefined, signal),
  ]) : [sampleCourses, sampleDocs, sampleNotes];
  return [
    ...courses.map(({ id, title }) => ({
      label: title, icon: "book-open", detail: "Môn học", path: { pathname: "/course/[id]", params: { id } },
    })),
    ...documents.map(({ id, original_name }) => ({
      label: original_name, icon: "file-text", detail: "Tài liệu", path: { pathname: "/documents", params: token ? { open_id: id } : {} },
    })),
    ...notes.map(({ id, title }) => ({
      label: title, icon: "notebook-pen", detail: "Ghi chú", path: { pathname: "/notes", params: token ? { open_id: id } : {} },
    })),
  ];
}

const normalize = (s: string) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/g, "d");

export function QuickPanel({ tasks, navigate, close }: { tasks: boolean; navigate: (path: Href) => void; close: () => void }) {
  const { token, demo } = useAuth();
  const [query, setQuery] = useState("");
  const [retry, setRetry] = useState(0);
  const [items, setItems] = useState<Destination[] | "error" | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setItems(null);
    loadWithTimeout(signal => getDestinations(token, tasks, signal), controller.signal)
      .then(result => { if (!controller.signal.aborted) setItems(result); })
      .catch(() => { if (!controller.signal.aborted) setItems("error"); });
    return () => controller.abort();
  }, [token, tasks, retry]);

  const term = normalize(query.trim());
  const filtered = Array.isArray(items) ? items.filter(i => normalize(i.label).includes(term)) : [];
  return <Sheet title={tasks ? "Nhắc việc" : "Tìm nhanh"} onClose={close} dismissOnBackdrop>
    {!tasks && <Field icon="search" autoFocus placeholder="Tìm môn, tài liệu, ghi chú" value={query} onChangeText={setQuery} />}
    {items === null ? <ActivityIndicator color={C.indigo} /> : items === "error" ? <>
      <Text accessibilityRole="alert" style={{ color: C.danger }}>Chưa thể tải danh sách.</Text>
      <Action secondary title="Thử lại" onPress={() => setRetry(v => v + 1)} />
    </> : <>
      {!filtered.length && <Text style={{ color: C.muted }}>
        {tasks ? demo ? "Đăng nhập để xem các việc cần làm." : "Bạn chưa có nhiệm vụ nào cần hoàn thành." : "Không có kết quả. Hãy thử từ khóa khác."}
      </Text>}
      {filtered.map((item, i) => <DestinationRow key={i} item={item} navigate={navigate} />)}
      {tasks && <Action secondary title="Về trang chủ" icon="house" onPress={() => navigate("/")} />}
    </>}
  </Sheet>;
}
