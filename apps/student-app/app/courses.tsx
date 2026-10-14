import { useCallback, useEffect, useState } from "react";
import { useRouter } from "expo-router";
import { Pressable, Text, View, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { sampleCourses } from "../src/data/demo";
import { request, type Course } from "../src/lib/api";
import { useAuth } from "../src/lib/auth";

export default function Courses() {
  const { token, demo } = useAuth();
  const [courses, setCourses] = useState<Course[]>([]);
  const [title, setTitle] = useState("");
  const [subject, setSubject] = useState("");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState("");
  const router = useRouter();
  const { width } = useWindowDimensions();
  const refresh = useCallback(() => {
    if (token)
      request<Course[]>("/courses", token)
        .then(setCourses)
        .catch((err) => setError(err.message));
  }, [token]);
  useEffect(() => {
    refresh();
  }, [refresh]);
  async function add() {
    if (!title.trim() || !token) return;
    try {
      setError("");
      await request<Course>("/courses", token, {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          subject: subject.trim() || "Cá nhân",
        }),
      });
      setAdding(false);
      setTitle("");
      setSubject("");
      refresh();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const list = demo
    ? sampleCourses.map((c) => ({ ...c, description: "", created_at: "" }))
    : courses.map((c) => ({
        ...c,
        icon: c.title[0].toUpperCase(),
        color: "#E5ECFF",
        progress: 0,
        detail: c.subject,
      }));
  return (
    <Shell>
      <Heading sub="Mỗi môn học là một thế giới nhỏ để khám phá.">
        Môn học của tôi 📚
      </Heading>
      {demo ? (
        <Pill tint={C.softYellow}>
          Dữ liệu minh họa · Đăng nhập để tạo môn thật
        </Pill>
      ) : (
        <Action
          title={adding ? "Đóng form tạo môn" : "+ Thêm môn học"}
          onPress={() => setAdding((v) => !v)}
        />
      )}
      {adding && !demo && (
        <Card style={{ gap: 10, marginTop: 16 }}>
          <Field
            placeholder="Tên môn học (ví dụ: Giải thuật)"
            value={title}
            onChangeText={setTitle}
          />
          <Field
            placeholder="Lĩnh vực (ví dụ: CNTT)"
            value={subject}
            onChangeText={setSubject}
          />
          <Action title="Lưu môn học" onPress={add} />
        </Card>
      )}
      {!!error && (
        <Text style={{ marginTop: 12, color: C.danger }}>{error}</Text>
      )}
      {!demo && !courses.length && (
        <Card style={{ marginTop: 18 }}>
          <Text style={{ color: C.muted }}>
            Chưa có môn học nào. Hãy tạo môn đầu tiên của bạn.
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
        {list.map((course, i) => (
          <Pressable
            key={course.id}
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
            <View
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
            </View>
            <Text style={{ color: C.indigo, fontWeight: "700", fontSize: 12 }}>
              {demo ? `${course.progress}% minh họa` : "Mở không gian học →"}
            </Text>
          </Pressable>
        ))}
      </View>
    </Shell>
  );
}
