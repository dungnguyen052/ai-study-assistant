import { useEffect, useState } from "react";
import { Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Card, Heading, Label, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";
import { learningApi, type LearningProgress } from "../src/lib/learning";

export default function Progress() {
  const { token, demo } = useAuth();
  const [data, setData] = useState<LearningProgress | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setData(null); setError("");
    if (!demo && token) {
      setLoading(true);
      learningApi.progress(token, controller.signal)
        .then(setData)
        .catch((err) => { if ((err as Error).name !== "AbortError") setError((err as Error).message); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }
    return () => controller.abort();
  }, [demo, token]);
  return <Shell>
    <Heading sub="Tính trực tiếp từ lịch sử quiz và trạng thái flashcard.">Tiến độ học tập</Heading>
    {demo && <Pill tint={C.softYellow}>Đăng nhập để xem dữ liệu tiến độ thật</Pill>}
    {loading && <Text style={{ color: C.muted }}>Đang tải tiến độ...</Text>}
    {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
    {data && <>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12, marginVertical: 18 }}>
        {[
          [`${data.quiz.attempt_count}`, "Lượt làm quiz"],
          [`${data.quiz.average_score}%`, "Điểm quiz trung bình"],
          [`${data.quiz.correct_rate}%`, "Tỷ lệ trả lời đúng"],
          [`${data.flashcards.studied_count}`, "Flashcard đã học"],
          [`${data.flashcards.remembered_count}`, "Thẻ đã nhớ"],
          [`${data.flashcards.not_remembered_count}`, "Thẻ chưa nhớ"],
        ].map(([value, label]) => <Card key={label} style={{ minWidth: 150, flexGrow: 1 }}><Text style={{ color: C.indigo, fontSize: 27, fontWeight: "900" }}>{value}</Text><Text style={{ color: C.muted }}>{label}</Text></Card>)}
      </View>
      <View style={{ gap: 10 }}><Label>Theo môn học</Label>{data.courses.map((course) => <Card key={course.course_id} style={{ gap: 5 }}><Text style={{ color: C.ink, fontWeight: "800" }}>{course.title}</Text><Text style={{ color: C.muted }}>Quiz: {course.quiz_attempt_count} lượt · điểm TB {course.average_quiz_score}%</Text><Text style={{ color: C.muted }}>Flashcard: {course.flashcards_remembered}/{course.flashcards_studied} đã nhớ</Text></Card>)}{!data.courses.length && <Text style={{ color: C.muted }}>Chưa có môn học.</Text>}</View>
      <View style={{ gap: 10, marginTop: 18 }}><Label>Lịch sử quiz gần đây</Label>{data.quiz.recent_attempts.map((attempt) => <Card key={attempt.id}><Text style={{ color: C.ink }}>{attempt.correct_count}/{attempt.total_questions} · {attempt.score_percent}%</Text><Text style={{ color: C.muted, fontSize: 12 }}>{new Date(attempt.submitted_at).toLocaleString()}</Text></Card>)}{!data.quiz.recent_attempts.length && <Text style={{ color: C.muted }}>Chưa có lượt làm quiz.</Text>}</View>
    </>}
  </Shell>;
}
