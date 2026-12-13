import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useRef, useState } from "react";
import { ActivityIndicator, View, StyleSheet, Pressable, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { StudyTaskPanel } from "../src/components/study-task-panel";
import { Action, Card, Label, Icon, Illustration, CourseArt, Text } from "../src/components/ui";
import { ScoreRing } from "../src/components/practice-ui";
import { practiceApi, type PracticeSummary } from "../src/lib/practice";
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
        detail: c.subject,
      })) : [];

  function openCourse(id: string) {
    const index = shownCourses.findIndex(course => course.id === id);
    router.push({ pathname: "/course/[id]", params: { id, art: String(Math.max(0, index) % 3) } });
  }

  function resume(item: LastOpened) {
    router.push({
      pathname: item.kind === "document" ? "/documents" : "/notes",
      params: { open_id: item.content_id },
    });
  }
  const columns = width >= 1050;
  const mobile = width <= 620;
  const large = width >= 1220;
  const artWidth = mobile ? Math.min(130, Math.round(width * 0.32)) : columns ? (large ? 255 : 165) : 232;
  const list = shownCourses.slice(0, width > 780 ? 4 : 2);
  const tileWidth = mobile ? "100%" : (list.length === 3 && (large || !columns) ? "31.6%" : "48%");
  const rowCover = list.length === 1 && !mobile;
  const catalog = (
    <View style={{ gap: 6 }}>
      <View style={[styles.row, { justifyContent: "space-between" }]}>
        <Label>{demo ? "Môn học minh họa" : "Môn học của bạn"}</Label>
        <Pressable accessibilityRole="button" accessibilityLabel="Xem tất cả" onPress={() => router.navigate("/courses")}
          style={[styles.row, { minHeight: 44, gap: 6 }]}>
          <Text style={styles.link}>Xem tất cả</Text>
          <Icon name="arrow-right" color={C.indigo} size={16} />
        </Pressable>
      </View>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
        {list.map((course, index) => (
          <Pressable key={course.id} accessibilityRole="button" accessibilityLabel={"Mở môn học " + course.title}
            onPress={() => openCourse(course.id)}
            style={({ pressed, hovered }: { pressed: boolean; hovered?: boolean }) => [styles.tile,
              { width: tileWidth, flexGrow: 1, flexDirection: mobile || rowCover ? "row" : "column", padding: mobile ? 10 : 0,
                borderColor: pressed || hovered ? C.indigo : C.stroke }]}>
            <View style={mobile ? { width: 94, alignSelf: "center", overflow: "hidden", borderRadius: 14 } : rowCover ? { width: "36%" } : undefined}>
              <CourseArt index={index} height={mobile ? 88 : rowCover ? 142 : 125} />
            </View>
            <View style={{ flex: 1, padding: mobile ? 8 : 16, gap: 6 }}>
              <Text style={{ fontSize: 20, fontWeight: "800" }} numberOfLines={2}>{course.title}</Text>
              <Text style={{ fontSize: 13, color: C.muted, marginBottom: 5 }} numberOfLines={2}>{course.detail}</Text>
              <View style={[styles.row, { marginTop: "auto" }]}>
                <Text style={styles.link}>Mở môn</Text><Icon name="arrow-right" color={C.indigo} size={16} />
              </View>
            </View>
          </Pressable>
        ))}
      </View>
      {list.length === 1 && !demo && (
        <View style={[styles.row, { flexWrap: "wrap", gap: 7, marginTop: 4 }]}>
          <Action title="Mở tài liệu" compact icon="folder-open" secondary onPress={() => router.push({ pathname: "/documents", params: { course_id: list[0].id } })} />
          <Action title="Viết ghi chú" compact icon="notebook-pen" secondary onPress={() => router.push({ pathname: "/notes", params: { course_id: list[0].id, compose: "1" } })} />
          {!mobile && <Action title="Luyện tập môn này" compact icon="list-checks" secondary onPress={() => router.push({ pathname: "/practice", params: { course_id: list[0].id } })} />}
        </View>
      )}
      {!demo && courses.status === "loading" && <ActivityIndicator accessibilityLabel="Đang tải môn học" color={C.indigo} />}
      {!demo && courses.status === "error" && (
        <Card style={{ gap: 12 }}>
          <Text accessibilityRole="alert" style={{ color: C.danger }}>Không thể tải danh sách môn học.</Text>
          <Action title="Thử tải lại môn học" onPress={refreshCourses} secondary />
        </Card>
      )}
      {!demo && courses.status === "ready" && !list.length && (
        <Card style={{ gap: 12 }}>
          <Text style={{ color: C.muted }}>Bạn chưa có môn học. Vào Môn học để tạo nhé!</Text>
          <Action title="Đến Môn học" secondary icon="book-open" onPress={() => router.navigate("/courses")} />
        </Card>
      )}
    </View>
  );

  const buttons = item && !demo ? (
    <View style={[styles.row, { flexWrap: "wrap", gap: 8 }]}>
      <Action title="Mở lại" icon={item.kind === "document" ? "book-open" : "notebook-pen"} compact={!large} onPress={() => resume(item)} />
      {item.kind === "document" && <Action title="Hỏi về tệp này" icon="sparkles" secondary compact={!large}
        onPress={() => router.push({ pathname: "/tutor", params: { document_id: item.content_id } })} />}
    </View>
  ) : demo || lastOpened.status === "ready" ? (
    <Action title="Khám phá môn học" icon="book-open" onPress={() => router.navigate("/courses")} />
  ) : null;
  return (
    <Shell>
      <View style={[styles.row, { marginBottom: columns ? 15 : 12 }]}>
        <Text accessibilityRole="header" style={{ fontSize: mobile ? 27 : large ? 38 : 32, fontWeight: "800", flexShrink: 1, letterSpacing: -0.6 }}>
          Chào {user?.full_name.trim().split(/\s+/).pop() || "bạn"}, học tiếp nhé!
        </Text>
        <Icon name="sun" size={mobile ? 26 : 33} color="#D98122" />
      </View>
      <View style={{ flexDirection: columns ? "row" : "column", gap: columns ? 18 : 12 }}>
        <View style={[{ gap: 14, minWidth: 0 }, columns && { flex: 1.8 }]}>
          <View style={[styles.hero, { minHeight: mobile ? 172 : 205, padding: mobile ? 14 : large ? 21 : 16 }]}>
            <View style={styles.row}>
              <View style={{ flex: 1, gap: 8, alignItems: "flex-start" }}>
                <View style={[styles.row, { gap: 6 }]}>
                  <Icon name="book-open" size={16} color={C.green} />
                  <Text style={{ color: C.green, fontSize: 12, fontWeight: "800", letterSpacing: 0.6 }}>TIẾP TỤC HỌC</Text>
                </View>
                {!demo && lastOpened.status === "loading" && <ActivityIndicator accessibilityLabel="Đang tải học liệu gần nhất" color={C.green} />}
                {!demo && lastOpened.status === "error" && <>
                  <Text accessibilityRole="alert" style={{ color: C.danger }}>Không thể tải học liệu gần nhất.</Text>
                  <Action title="Thử tải lại học liệu" onPress={refreshLearning} secondary />
                </>}
                {(demo || lastOpened.status === "ready") && <>
                  <Text numberOfLines={3} style={{ fontSize: mobile ? 21 : large ? 31 : 25, fontWeight: "800" }}>
                    {item?.title ?? "Bắt đầu từ một môn học"}
                  </Text>
                  {item && linkedCourseId && item.course_title ? (
                    <Pressable accessibilityRole="button" accessibilityLabel={item.course_title} onPress={() => openCourse(linkedCourseId)}
                      style={{ minHeight: 37, justifyContent: "center" }}>
                      <Text numberOfLines={2} style={{ fontSize: mobile ? 13 : 14, color: C.deep, fontWeight: "700" }}>
                        {item.course_title}  ›
                      </Text>
                    </Pressable>
                  ) : <Text style={{ fontSize: 14, color: "#3E605D" }}>
                    {item ? (item.kind === "document" ? "Tài liệu" : "Ghi chú") : "Học liệu bạn mở gần nhất sẽ hiện ở đây."}
                  </Text>}
                </>}
                {large && buttons}
              </View>
              <Illustration name="study" width={artWidth} height={Math.round(artWidth * 0.675)} />
            </View>
            {!large && buttons}
          </View>
          {columns && catalog}
        </View>
        <View style={[{ gap: 14, minWidth: 0 }, columns && { flex: 1, minWidth: 318 }]}>
          <StudyTaskPanel courses={courses} onRetryCourses={refreshCourses} />
          {!columns && catalog}
          {demo ? (
            <Card tint={C.softYellow} style={{ gap: 14 }}>
              <Label>Bản xem trước</Label>
              <Text>Đăng nhập để lưu tài liệu, theo dõi việc cần làm và xem tiến độ học tập.</Text>
              <Action title="Tạo tài khoản để lưu dữ liệu thật" secondary onPress={() => router.push("/sign-in")} />
            </Card>
          ) : token && <LastAttempt token={token} />}
        </View>
      </View>
    </Shell>
  );
}

function LastAttempt({ token }: { token: string }) {
  const router = useRouter();
  const [latest, setLatest] = useState<LoadState<PracticeSummary | null>>({ status: "loading" });
  useFocusEffect(useCallback(() => {
    const controller = new AbortController();
    loadWithTimeout(signal => practiceApi.listAttempts(token, { limit: 1 }, signal), controller.signal)
      .then(({ items }) => { if (!controller.signal.aborted) setLatest({ status: "ready", data: items[0] ?? null }); })
      .catch(() => { if (!controller.signal.aborted) setLatest({ status: "error" }); });
    return () => controller.abort();
  }, [token]));
  const attempt = latest.status === "ready" ? latest.data : null;
  return <Card style={{ gap: 14 }}>
    <View style={[styles.row, { justifyContent: "space-between" }]}>
      <Label>Lượt gần nhất</Label>
      <Pressable accessibilityRole="button" accessibilityLabel="Xem tiến độ" onPress={() => router.navigate("/progress")} style={[styles.row, { minHeight: 44 }]}>
        <Text style={styles.link}>Tiến độ</Text><Icon name="arrow-right" color={C.indigo} size={16} />
      </Pressable>
    </View>
    {latest.status === "loading" ? <ActivityIndicator color={C.indigo} /> : attempt ? <>
      <View style={styles.row}>
        <ScoreRing value={attempt.score} size={80} />
        <View style={{ flex: 1 }}>
          <Text style={{ color: C.muted, fontSize: 13 }}>{attempt.source_attempt_id ? "Ôn câu sai" : "Bài gốc"}</Text>
          <Text style={{ fontSize: 19, fontWeight: "800" }}>{attempt.quiz_title}</Text>
          <Text style={{ color: C.muted, fontSize: 13 }}>Đúng {attempt.correct_count}/{attempt.question_count} câu</Text>
        </View>
      </View>
      <Action title="Xem lại bài làm" icon="history" secondary onPress={() => router.push({ pathname: "/practice", params: { attempt_id: attempt.id } })} />
    </> : <>
      <Text style={{ color: C.muted }}>{latest.status === "error" ? "Chưa thể tải lượt làm gần nhất." : "Kết quả sẽ hiện ở đây sau khi bạn nộp bài."}</Text>
      <Action title="Đến Luyện tập" secondary icon="list-checks" onPress={() => router.navigate("/practice")} />
    </>}
  </Card>;
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", gap: 10, alignItems: "center" },
  tile: { overflow: "hidden", borderRadius: 21, backgroundColor: C.white, borderWidth: 1 },
  hero: { backgroundColor: C.softMint, borderRadius: 23, justifyContent: "center", gap: 15 },
  link: { color: C.indigo, fontSize: 14, fontWeight: "800" },
});
