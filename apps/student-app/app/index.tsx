import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { View, Text, Pressable, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { Card, Heading, Label, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { sampleCourses } from "../src/data/demo";
import { useAuth } from "../src/lib/auth";
import { request, type Course } from "../src/lib/api";
import { learningApi, type DashboardData } from "../src/lib/learning";

export default function Home() {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const { demo, user, token } = useAuth();
  const [liveCourses, setLiveCourses] = useState<Course[]>([]);
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setLiveCourses([]); setDashboard(null); setLoadError("");
    if (token) {
      setLoading(true);
      Promise.all([
        request<Course[]>("/courses", token, { signal: controller.signal }),
        learningApi.dashboard(token, controller.signal),
      ]).then(([courses, data]) => { setLiveCourses(courses); setDashboard(data); })
        .catch((error) => { if ((error as Error).name !== "AbortError") setLoadError((error as Error).message); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }
    return () => controller.abort();
  }, [token]);
  const shownCourses = demo
    ? sampleCourses
    : liveCourses.map((c) => ({
        ...c,
        icon: c.title.slice(0, 1).toUpperCase(),
        color: C.lavender,
        progress: 0,
        detail: c.subject,
      }));
  const cols = width >= 1100 ? 4 : width >= 650 ? 2 : 2;
  const go = (route: string) => router.push(route as never);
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
      <Heading sub="Bạn muốn bắt đầu từ đâu?">Cùng bắt đầu nhé ✨</Heading>
      {!demo && loading && <Text style={{ color: C.muted, marginBottom: 12 }}>Đang tải dữ liệu...</Text>}
      {!demo && !!loadError && <Card style={{ marginBottom: 12 }}><Text accessibilityRole="alert" style={{ color: C.danger }}>{loadError}</Text></Card>}
      {!demo && dashboard && <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8, marginBottom: 18 }}>
        <Pill tint={C.softMint}>{dashboard.counts.courses} môn học</Pill>
        <Pill tint={C.softMint}>{dashboard.counts.documents} tài liệu</Pill>
        <Pill tint={C.softMint}>{dashboard.counts.quizzes} quiz</Pill>
        <Pill tint={C.softMint}>{dashboard.counts.flashcard_decks} bộ thẻ</Pill>
      </View>}
      <View
        style={{
          flexDirection: "row",
          flexWrap: "wrap",
          gap: 12,
          marginBottom: 28,
        }}
      >
        {[
          {
            title: "Môn học",
            desc: "Góc kiến thức của tôi",
            bg: "#E3E9FF",
            icon: "▤",
            path: "/courses",
          },
          {
            title: "Tài liệu",
            desc: "Lưu và tìm dễ dàng",
            bg: "#FFE4D9",
            icon: "▣",
            path: "/documents",
          },
          {
            title: "Luyện tập",
            desc: "Thử sức từng chút",
            bg: "#DAF2E7",
            icon: "◈",
            path: "/practice",
          },
          {
            title: "Ghi chú",
            desc: "Bắt lấy ý tưởng",
            bg: "#FFF1C8",
            icon: "✎",
            path: "/notes",
          },
          {
            title: "Flashcard",
            desc: "Học và đánh dấu đã nhớ",
            bg: "#E7E3FF",
            icon: "▢",
            path: "/flashcards",
          },
          {
            title: "Tiến độ",
            desc: "Dữ liệu học tập thực tế",
            bg: "#E5F3E9",
            icon: "▥",
            path: "/progress",
          },
        ].map((a) => (
          <Pressable
            key={a.path}
            onPress={() => go(a.path)}
            style={{
              width: cols === 4 ? "23.5%" : "47.5%",
              flexGrow: 1,
              minHeight: 123,
              backgroundColor: a.bg,
              borderRadius: 20,
              padding: 17,
              justifyContent: "space-between",
            }}
          >
            <Text style={{ fontSize: 27, color: C.indigo, fontWeight: "900" }}>
              {a.icon}
            </Text>
            <View>
              <Text style={{ fontSize: 16, color: C.ink, fontWeight: "800" }}>
                {a.title} ↗
              </Text>
              <Text style={{ marginTop: 3, fontSize: 12, color: C.muted }}>
                {a.desc}
              </Text>
            </View>
          </Pressable>
        ))}
      </View>
      <View
        style={{
          flexDirection: "row",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 14,
        }}
      >
        <Label>Môn học gần đây</Label>
        <Pressable onPress={() => go("/courses")}>
          <Text style={{ color: C.indigo, fontWeight: "700" }}>
            Xem tất cả →
          </Text>
        </Pressable>
      </View>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
        {shownCourses.slice(0, width > 780 ? 4 : 2).map((course) => (
          <Pressable
            key={course.id}
            onPress={() => go(`/course/${course.id}`)}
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
      {!demo && !shownCourses.length && (
        <Card style={{ marginTop: 18 }}>
          <Text style={{ color: C.muted }}>
            Bạn chưa có môn học. Vào Môn học để tạo nhé!
          </Text>
        </Card>
      )}
      {demo && (
        <View style={{ marginTop: 24, gap: 7 }}>
          <Pill tint={C.softYellow}>Dữ liệu màn hình là mẫu thiết kế</Pill>
          <Pressable onPress={() => go("/sign-in")}>
            <Text style={{ color: C.indigo, fontWeight: "800", marginTop: 6 }}>
              Tạo tài khoản để lưu dữ liệu thật →
            </Text>
          </Pressable>
        </View>
      )}
    </Shell>
  );
}
