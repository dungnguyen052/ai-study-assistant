import { useCallback, useEffect, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Pressable, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, CourseArt, Icon, Pill, Text, courseTint } from "../src/components/ui";
import { LibraryGrid, LibraryHeader, LibrarySearch } from "../src/components/course-picker";
import { CourseForm } from "../src/components/course-form";
import { C } from "../src/theme/tokens";
import { sampleCourses } from "../src/data/demo";
import { type Course } from "../src/lib/api";
import { courseApi, courseErrorMessage, type CourseInput } from "../src/lib/courses";
import { useAuth } from "../src/lib/auth";
import { loadWithTimeout } from "../src/lib/load";
import { normalizeSearchText } from "../src/lib/search";

function CourseRow({ course, compact }: { course: Course & { index: number }; compact: boolean }) {
  const router = useRouter();
  return (
    <Card style={{ width: "100%", flexDirection: compact ? "column" : "row", overflow: "hidden", padding: 0, alignItems: "center", gap: 0 }}>
      <Pressable accessibilityRole="button" accessibilityLabel={"Mở môn học " + course.title}
        onPress={() => router.push({
          pathname: "/course/[id]", params: { id: course.id, art: String(course.index % 3) },
        })}
        style={({ pressed }) => ({
          flex: compact ? undefined : 1, minWidth: 0, flexDirection: "row", alignSelf: "stretch",
          backgroundColor: pressed ? C.mist : C.white,
        })}>
        <View style={{ width: compact ? "33%" : "40%", maxWidth: 385, backgroundColor: courseTint(course.index), justifyContent: "center" }}>
          <CourseArt index={course.index} height={compact ? 115 : 180} />
        </View>
        <View style={{ flex: 1, minWidth: 0, gap: 5, justifyContent: "center", padding: compact ? 12 : 20 }}>
          <Text face="heading" style={{ fontWeight: "900", fontSize: compact ? 20 : 25 }} numberOfLines={2}>{course.title}</Text>
          <Text numberOfLines={1} style={{ fontWeight: "700", color: C.muted }}>{course.subject || "Cá nhân"}</Text>
          {!!course.description && <Text numberOfLines={2} style={{ fontSize: 14 }}>{course.description}</Text>}
          <View style={{
            alignSelf: "flex-start", flexDirection: "row", alignItems: "center", gap: 10, marginTop: 7,
            minHeight: 44, paddingHorizontal: 15, backgroundColor: C.indigo, borderRadius: 14,
          }}>
            <Text style={{ fontWeight: "800", color: C.white }}>Mở môn</Text>
            <Icon name="arrow-right" size={17} color={C.white} />
          </View>
        </View>
      </Pressable>
      <View style={compact ? {
        flexDirection: "row", flexWrap: "wrap", width: "100%", gap: 10, padding: 12,
        borderTopWidth: 1, borderColor: C.stroke,
      } : { width: "23%", minWidth: 142, gap: 12, paddingHorizontal: 16, borderLeftWidth: 1, borderColor: C.stroke }}>
        <Action title="Tài liệu" icon="file-text" secondary compact accessibilityLabel={"Tài liệu của " + course.title}
          onPress={() => router.push({ pathname: "/documents", params: { course_id: course.id } })} />
        <Action title="Ghi chú" icon="notebook-pen" secondary compact accessibilityLabel={"Ghi chú của " + course.title}
          onPress={() => router.push({ pathname: "/notes", params: { course_id: course.id } })} />
      </View>
    </Card>
  );
}

export default function Courses() {
  const { token, demo } = useAuth();
  const [courses, setCourses] = useState<Course[]>([]);
  const [query, setQuery] = useState("");
  const [adding, setAdding] = useState(false);
  const [loading, setLoading] = useState(!demo);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const pendingLoad = useRef<AbortController | null>(null);
  const activeToken = useRef(token);
  activeToken.current = token;
  const router = useRouter();
  const refresh = useCallback(() => {
    pendingLoad.current?.abort();
    if (!token || demo) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    pendingLoad.current = controller;
    setLoading(true);
    setError("");
    loadWithTimeout((signal) => courseApi.list(token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setCourses(data); })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(courseErrorMessage(err));
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
  }, [token, demo]);
  useEffect(() => {
    setCourses([]);
    setQuery("");
    setAdding(false);
    setSuccess("");
    setError("");
  }, [token, demo]);
  useFocusEffect(useCallback(() => {
    refresh();
    return () => pendingLoad.current?.abort();
  }, [refresh]));
  async function add(input: CourseInput) {
    if (!token) throw new Error("Vui lòng đăng nhập để tạo môn học.");
    const created = await courseApi.create(input, token);
    if (activeToken.current !== token) return;
    setCourses((old) => [created, ...old.filter((c) => c.id !== created.id)]);
    setAdding(false);
    setSuccess("Đã tạo môn học.");
    refresh();
  }
  const list = demo
    ? sampleCourses.map((course, index) => ({ ...course, index }))
    : courses.map((course, index) => ({ ...course, index, detail: course.subject, progress: 0 }));
  const search = normalizeSearchText(query);
  const matches = search ? list.filter((course) => normalizeSearchText(course.title).includes(search)) : list;
  return (
    <Shell>
      <View style={{ gap: 20 }}>
        <LibraryHeader title="Môn học" sub="Tất cả học liệu theo từng môn."
          action={demo ? undefined : {
            title: "Thêm môn", label: "Thêm môn học", icon: "plus", disabled: loading,
            onPress: () => { setAdding(true); setSuccess(""); },
          }} />
        {demo && <Pill tint={C.softYellow}>Dữ liệu minh họa · Đăng nhập để tạo môn thật</Pill>}
        {adding && !demo && <CourseForm onSave={add} onCancel={() => setAdding(false)} />}
        <LibrarySearch placeholder="Tìm môn học theo tên" value={query} onChangeText={setQuery} />
        {!!success && !demo && <Text accessibilityLiveRegion="polite" style={{ color: C.green }}>{success}</Text>}
        {!demo && loading && (
          <View style={{ gap: 8 }}>
            <ActivityIndicator color={C.indigo} />
            <Text style={{ color: C.muted }}>Đang tải môn học...</Text>
          </View>
        )}
        {!demo && !!error && (
          <Card style={{ gap: 12 }}>
            <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>
            <Action title="Thử tải lại" onPress={refresh} secondary disabled={loading} />
          </Card>
        )}
        {(!loading || demo) && !error && (matches.length === 0 ? (
          <Card>
            <Text style={{ color: C.muted }}>
              {search ? "Không tìm thấy môn học phù hợp." : "Chưa có môn học nào. Hãy tạo môn đầu tiên của bạn."}
            </Text>
          </Card>
        ) : (
          <LibraryGrid count={matches.length}>{(itemWidth, compact) => matches.map((course) => (
            matches.length === 1 && "description" in course
              ? <CourseRow course={course} compact={compact} key={course.id} />
              :
            <Pressable key={course.id} accessibilityRole="button" accessibilityLabel={"Mở môn học " + course.title}
              onPress={() => router.push({
                pathname: "/course/[id]", params: { id: course.id, art: String(course.index % 3) },
              })}
              style={({ pressed }) => ({
                width: itemWidth, flexDirection: compact ? "row" : "column", overflow: "hidden",
                alignItems: compact ? "center" : "stretch", padding: compact ? 10 : 0, gap: compact ? 15 : 0,
                borderRadius: 21, borderWidth: 1, borderColor: pressed ? C.indigo : C.stroke, backgroundColor: C.white,
              })}>
              <View style={compact ? { width: 88, borderRadius: 14, overflow: "hidden" } : undefined}>
                <CourseArt index={course.index} height={compact ? 94 : matches.length === 2 ? 169 : 146} />
              </View>
              <View style={{ flex: compact ? 1 : undefined, minWidth: 0, padding: compact ? 0 : 19, gap: compact ? 4 : 7 }}>
                <Text face="heading" numberOfLines={2}
                  style={{ color: C.ink, fontWeight: "900", fontSize: compact ? 18 : 20 }}>{course.title}</Text>
                <Text numberOfLines={1} style={{ color: C.muted, fontSize: compact ? 13 : 14 }}>{course.detail || "Cá nhân"}</Text>
                {demo && <View style={{ height: 6, backgroundColor: C.canvas, borderRadius: 20, overflow: "hidden" }}>
                  <View style={{ height: "100%", width: `${course.progress}%`, backgroundColor: C.indigo }} />
                </View>}
                <View style={{ flexDirection: "row", gap: 6, marginTop: 4, alignItems: "center" }}>
                  <Text style={{ color: C.indigo, fontWeight: "800", fontSize: 14 }}>
                    {demo ? course.progress + "% minh họa" : "Mở môn"}
                  </Text>
                  <Icon name="arrow-right" color={C.indigo} size={16} />
                </View>
              </View>
            </Pressable>
          ))}</LibraryGrid>
        ))}
      </View>
    </Shell>
  );
}
