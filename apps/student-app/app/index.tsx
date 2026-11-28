import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useRef, useState } from "react";
import { ActivityIndicator, View, Text, Pressable, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { StudyTaskPanel } from "../src/components/study-task-panel";
import { Action, Card, Label, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { sampleCourses } from "../src/data/demo";
import { useAuth } from "../src/lib/auth";
import type { Course } from "../src/lib/api";
import { courseApi } from "../src/lib/courses";
import { getLastOpened, type LastOpened } from "../src/lib/learning";
import { loadWithTimeout } from "../src/lib/load";

type LoadState<T> = { status: "loading" | "error" } | { status: "ready"; data: T };

export default function Home() {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { demo, user, token } = useAuth();
  const [courses, setCourses] = useState<LoadState<Course[]>>({ status: "loading" });
  const [lastOpened, setLastOpened] = useState<LoadState<LastOpened | null>>({ status: "loading" });
  const pendingCourses = useRef<AbortController | null>(null);
  const pendingLearning = useRef<AbortController | null>(null);

  const refreshCourses = useCallback(() => {
    if (!token) return;
    pendingCourses.current?.abort();
    const controller = new AbortController();
    pendingCourses.current = controller;
    setCourses({ status: "loading" });
    loadWithTimeout((signal) => courseApi.list(token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setCourses({ status: "ready", data }); })
      .catch(() => { if (!controller.signal.aborted) setCourses({ status: "error" }); });
  }, [token]);

  const refreshLearning = useCallback(() => {
    if (!token) return;
    pendingLearning.current?.abort();
    const controller = new AbortController();
    pendingLearning.current = controller;
    setLastOpened({ status: "loading" });
    loadWithTimeout((signal) => getLastOpened(token, signal), controller.signal)
      .then((data) => { if (!controller.signal.aborted) setLastOpened({ status: "ready", data }); })
      .catch(() => { if (!controller.signal.aborted) setLastOpened({ status: "error" }); });
  }, [token]);

  useFocusEffect(useCallback(() => {
    refreshCourses();
    refreshLearning();
    return () => {
      pendingCourses.current?.abort();
      pendingLearning.current?.abort();
    };
  }, [refreshCourses, refreshLearning]));

  const item = lastOpened.status === "ready" ? lastOpened.data : null;
  const linkedCourseId = item?.course_id;
  const shownCourses = demo
    ? sampleCourses
    : courses.status === "ready" ? courses.data.map((c) => ({
        ...c,
        icon: c.title.slice(0, 1).toUpperCase(),
        color: C.lavender,
        detail: c.subject,
      })) : [];

  function openCourse(id: string) {
    router.push({ pathname: "/course/[id]", params: { id } });
  }

  function resume(item: LastOpened) {
    router.push({
      pathname: item.kind === "document" ? "/documents" : "/notes",
      params: { open_id: item.content_id },
    });
  }
  return (
    <Shell>
      <View
        style={{
          flexDirection: width > 970 ? "row" : "column",
          alignItems: "stretch",
          gap: 18,
          marginBottom: 22,
        }}
      >
        <View style={{ flex: 1, paddingTop: 16 }}>
          <Text style={{ fontSize: 14, color: C.muted, marginBottom: 11 }}>
            Học một chút, giỏi hơn mỗi ngày ✦
          </Text>
          <Text
            style={{
              fontSize: width < 500 ? 31 : 43,
              color: C.ink,
              fontWeight: "900",
              letterSpacing: -1.5,
              lineHeight: width < 500 ? 41 : 52,
            }}
          >
            Chào {user?.full_name.split(" ").pop() ?? "bạn"} hôm nay học gì nhỉ?
          </Text>
          <Text
            style={{
              marginTop: 13,
              color: C.muted,
              fontSize: 14,
              lineHeight: 23,
            }}
          >
            Một nơi nhỏ xinh để tài liệu, ghi chú và ý tưởng luôn ở bên bạn.
          </Text>
        </View>
        <Card
          tint={C.softPeach}
          style={{
            flex: width > 970 ? 0.55 : undefined,
            minHeight: 160,
            justifyContent: "space-between",
            overflow: "hidden",
          }}
        >
          <Text style={{ color: C.indigo, fontSize: 13, fontWeight: "800" }}>
            LỜI NHẮN HÔM NAY ♡
          </Text>
          <Text
            style={{
              fontSize: 24,
              lineHeight: 34,
              color: C.ink,
              fontWeight: "800",
              maxWidth: 280,
            }}
          >
            “Cứ tiến lên, theo nhịp của riêng mình.”
          </Text>
          <Text style={{ alignSelf: "flex-end", fontSize: 43 }}>☀️ 🌱</Text>
        </Card>
      </View>
      <Card tint={C.softMint} style={{ gap: 12, marginBottom: 24 }}>
        <Label>Tiếp tục học</Label>
        {!demo && lastOpened.status === "loading" && (
          <View style={{ flexDirection: "row", gap: 10 }}>
            <ActivityIndicator color={C.indigo} />
            <Text style={{ color: C.muted }}>Đang tải học liệu gần nhất…</Text>
          </View>
        )}
        {!demo && lastOpened.status === "error" && (
          <>
            <Text accessibilityRole="alert" style={{ color: C.danger }}>Không thể tải học liệu gần nhất.</Text>
            <Action title="Thử tải lại học liệu" onPress={refreshLearning} secondary />
          </>
        )}
        {(demo || (lastOpened.status === "ready" && !item)) && (
          <Text style={{ color: C.muted, lineHeight: 22 }}>
            Chọn một môn học để bắt đầu. Học liệu bạn mở gần nhất sẽ hiện ở đây.
          </Text>
        )}
        {!demo && item && (
          <>
            <Text style={{ color: C.muted }}>{item.kind === "document" ? "Tài liệu" : "Ghi chú"}</Text>
            <Text style={{ color: C.ink, fontSize: 19, fontWeight: "800" }}>{item.title}</Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title="Mở lại" onPress={() => resume(item)} />
              {linkedCourseId && item.course_title && (
                <Action title={item.course_title} onPress={() => openCourse(linkedCourseId)} secondary />
              )}
            </View>
          </>
        )}
      </Card>
      <StudyTaskPanel courses={courses} onRetryCourses={refreshCourses} />
      <View
        style={{
          flexDirection: "row",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 14,
        }}
      >
        <Label>{demo ? "Môn học minh họa" : "Môn học mới thêm"}</Label>
        <Pressable accessibilityRole="button" onPress={() => router.navigate("/courses")}>
          <Text style={{ color: C.indigo, fontWeight: "700" }}>
            Xem tất cả →
          </Text>
        </Pressable>
      </View>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
        {shownCourses.slice(0, width > 780 ? 4 : 2).map((course) => (
          <Pressable
            key={course.id}
            accessibilityRole="button"
            onPress={() => openCourse(course.id)}
            style={{
              flexGrow: 1,
              width: width > 1050 ? "22%" : width > 600 ? "45%" : "46%",
              backgroundColor: C.white,
              borderRadius: 19,
              padding: 15,
              borderWidth: 1,
              borderColor: C.stroke,
              gap: 10,
            }}
          >
            <View
              style={{
                backgroundColor: course.color,
                height: 66,
                borderRadius: 13,
                justifyContent: "center",
                paddingHorizontal: 17,
              }}
            >
              <Text
                style={{ fontSize: 30, color: C.indigo, fontWeight: "900" }}
              >
                {course.icon}
              </Text>
            </View>
            <Text style={{ fontSize: 15, color: C.ink, fontWeight: "800" }}>
              {course.title}
            </Text>
            <Text style={{ fontSize: 11, color: C.muted }}>
              {course.detail}
            </Text>
          </Pressable>
        ))}
      </View>
      {!demo && courses.status === "loading" && (
        <View style={{ flexDirection: "row", gap: 10 }}>
          <ActivityIndicator color={C.indigo} />
          <Text style={{ color: C.muted }}>Đang tải môn học…</Text>
        </View>
      )}
      {!demo && courses.status === "error" && (
        <Card style={{ gap: 12 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>Không thể tải danh sách môn học.</Text>
          <Action title="Thử tải lại môn học" onPress={refreshCourses} secondary />
        </Card>
      )}
      {!demo && courses.status === "ready" && !shownCourses.length && (
        <Card style={{ marginTop: 18 }}>
          <Text style={{ color: C.muted }}>
            Bạn chưa có môn học. Vào Môn học để tạo nhé!
          </Text>
        </Card>
      )}
      {demo && (
        <View style={{ marginTop: 24, gap: 7 }}>
          <Pill tint={C.softYellow}>Dữ liệu màn hình là mẫu thiết kế</Pill>
          <Pressable accessibilityRole="button" onPress={() => router.push("/sign-in")}>
            <Text style={{ color: C.indigo, fontWeight: "800", marginTop: 6 }}>
              Tạo tài khoản để lưu dữ liệu thật →
            </Text>
          </Pressable>
        </View>
      )}
    </Shell>
  );
}
