import { useCallback, useEffect, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Pressable, Text, View, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Pill } from "../src/components/ui";
import { CourseForm } from "../src/components/course-form";
import { C } from "../src/theme/tokens";
import { sampleCourses } from "../src/data/demo";
import { type Course } from "../src/lib/api";
import { courseApi, courseErrorMessage, type CourseInput } from "../src/lib/courses";
import { useAuth } from "../src/lib/auth";
import { loadWithTimeout } from "../src/lib/load";
import { normalizeSearchText } from "../src/lib/search";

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
  const { width } = useWindowDimensions();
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
    ? sampleCourses.map((c) => ({ ...c, description: "", created_at: "" }))
    : courses.map((c) => ({
        ...c,
        icon: (Array.from(c.title)[0] || "▤").toUpperCase(),
        color: "#E5ECFF",
        progress: 0,
        detail: c.subject,
      }));
  const search = normalizeSearchText(query);
  const matches = search ? list.filter((course) => normalizeSearchText(course.title).includes(search)) : list;
  return (
    <Shell>
      <Heading sub="Mỗi môn học là một thế giới nhỏ để khám phá.">
        Môn học của tôi 📚
      </Heading>
      {demo ? (
        <Pill tint={C.softYellow}>
          Dữ liệu minh họa · Đăng nhập để tạo môn thật
        </Pill>
      ) : !adding && (
        <Action
          title="+ Thêm môn học"
          onPress={() => { setAdding(true); setSuccess(""); }}
          disabled={loading}
        />
      )}
      {adding && !demo && (
        <CourseForm onSave={add} onCancel={() => setAdding(false)} />
      )}
      <View style={{ marginTop: 12 }}>
        <Field placeholder="Tìm môn học theo tên" value={query} onChangeText={setQuery} />
      </View>
      {!!success && !demo && (
        <Text accessibilityLiveRegion="polite" style={{ marginTop: 12, color: C.indigo }}>{success}</Text>
      )}
      {!demo && loading && (
        <View style={{ marginTop: 18, gap: 8 }}>
          <ActivityIndicator color={C.indigo} />
          <Text style={{ color: C.muted }}>Đang tải môn học...</Text>
        </View>
      )}
      {!demo && !!error && (
        <Card style={{ marginTop: 16, gap: 12 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>
          <Action title="Thử tải lại" onPress={refresh} secondary disabled={loading} />
        </Card>
      )}
      {(!loading || demo) && !error && matches.length === 0 && (
        <Card style={{ marginTop: 18 }}>
          <Text style={{ color: C.muted }}>
            {search ? "Không tìm thấy môn học phù hợp." : "Chưa có môn học nào. Hãy tạo môn đầu tiên của bạn."}
          </Text>
        </Card>
      )}
      <View
        style={{
          flexDirection: "row",
          flexWrap: "wrap",
          gap: 13,
          marginTop: 20,
        }}
      >
        {(!loading || demo) && !error && matches.map((course, i) => (
          <Pressable
            key={course.id}
            accessibilityRole="button"
            accessibilityLabel={`Mở môn học ${course.title}`}
            onPress={() =>
              router.push({
                pathname: "/course/[id]",
                params: { id: course.id },
              })
            }
            style={{
              width: width > 1150 ? "30%" : width > 620 ? "47%" : "100%",
              flexGrow: 1,
              padding: 19,
              borderRadius: 21,
              borderWidth: 1,
              borderColor: C.stroke,
              backgroundColor: C.white,
              gap: 12,
            }}
          >
            <View
              style={{
                height: 106,
                backgroundColor:
                  course.color ||
                  [C.softPeach, C.softMint, C.softYellow][i % 3],
                borderRadius: 17,
                justifyContent: "center",
                padding: 22,
              }}
            >
              <Text
                style={{ fontSize: 44, color: C.indigo, fontWeight: "900" }}
              >
                {course.icon ?? "▤"}
              </Text>
            </View>
            <Text style={{ fontWeight: "900", fontSize: 19, color: C.ink }}>
              {course.title}
            </Text>
            <Text style={{ color: C.muted, fontSize: 13 }}>
              {course.detail ?? course.subject}
            </Text>
            {demo && <View
              style={{
                height: 7,
                backgroundColor: C.canvas,
                borderRadius: 20,
                overflow: "hidden",
              }}
            >
              <View
                style={{
                  height: "100%",
                  width: `${course.progress ?? 0}%`,
                  backgroundColor: C.indigo,
                  borderRadius: 20,
                }}
              />
            </View>}
            <Text style={{ color: C.indigo, fontWeight: "700", fontSize: 12 }}>
              {demo ? `${course.progress}% minh họa` : "Mở không gian học →"}
            </Text>
          </Pressable>
        ))}
      </View>
    </Shell>
  );
}
