import { useCallback, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Heading, Label } from "../src/components/ui";
import { useAuth } from "../src/lib/auth";
import { loadWithTimeout } from "../src/lib/load";
import { practiceApi, practiceErrorMessage, type PracticeProgress, type PracticeSummary } from "../src/lib/practice";
import { C } from "../src/theme/tokens";

type Ready = {
  status: "ready";
  data: PracticeProgress;
  nextCourseOffset: number;
  loadingMore?: boolean;
  moreError?: string;
};
type LoadState = { status: "loading" } | { status: "error"; message: string } | Ready;

const courseLimit = 20;
const recentLimit = 5;
const numberFormat = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });

function percent(value: number | null) {
  return value === null ? "—" : `${numberFormat.format(value)}%`;
}

export default function Progress() {
  const router = useRouter();
  const { demo, token } = useAuth();
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const pending = useRef<AbortController | null>(null);

  const load = useCallback((append?: Ready) => {
    if (!token || demo || (append && pending.current)) return;
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    const courseOffset = append?.nextCourseOffset ?? 0;
    setState(append ? { ...append, loadingMore: true, moreError: undefined } : { status: "loading" });

    void loadWithTimeout((signal) => practiceApi.getProgress(token, { courseLimit, recentLimit, courseOffset }, signal), controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        const groups = new Map(append?.data.courses.map((course) => [course.course_id, course]));
        for (const course of page.courses) groups.set(course.course_id, course);
        setState({ status: "ready", data: { ...page, courses: Array.from(groups.values()) }, nextCourseOffset: courseOffset + page.courses.length });
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        const message = practiceErrorMessage(reason);
        setState(append ? { ...append, loadingMore: false, moreError: message } : { status: "error", message });
      })
      .finally(() => {
        if (pending.current === controller) pending.current = null;
      });
  }, [token, demo]);

  useFocusEffect(useCallback(() => {
    load();
    return () => pending.current?.abort();
  }, [load]));

  const data = state.status === "ready" ? state.data : null;

  return (
    <Shell>
      <Heading sub="Kết quả từ các lượt luyện tập bạn đã nộp.">Tiến độ học tập 🌿</Heading>
      {demo || !token ? (
        <Card style={{ gap: 12 }}>
          <Text style={{ color: C.muted }}>Đăng nhập để xem tiến độ luyện tập của bạn.</Text>
          <Action title="Đăng nhập / tạo tài khoản" onPress={() => router.push("/sign-in")} />
        </Card>
      ) : (
        <View style={{ gap: 18 }}>
          {state.status === "loading" && (
            <View style={{ flexDirection: "row", gap: 10 }}>
              <ActivityIndicator color={C.indigo} />
              <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Đang tải tiến độ…</Text>
            </View>
          )}
          {state.status === "error" && (
            <Card style={{ gap: 12 }}>
              <Text accessibilityRole="alert" style={{ color: C.danger }}>{state.message}</Text>
              <Action title="Thử tải lại tiến độ" onPress={() => load()} secondary />
            </Card>
          )}
          {data?.attempt_count === 0 && (
            <Card style={{ gap: 12 }}>
              <Label>Bạn chưa nộp lượt luyện tập nào.</Label>
              <Action title="Đến Luyện tập" onPress={() => router.navigate("/practice")} />
            </Card>
          )}
          {data && data.attempt_count > 0 && (
            <>
              <ProgressTotals data={data} />
              <Card style={{ gap: 12 }}>
                <Label>Kết quả gần đây</Label>
                {data.recent_attempts.map((attempt) => (
                  <ResultRow
                    key={attempt.id}
                    attempt={attempt}
                    latest={attempt.id === data.latest_attempt?.id}
                    onOpen={() => router.push({ pathname: "/practice", params: { attempt_id: attempt.id } })}
                  />
                ))}
              </Card>
              <Card style={{ gap: 12 }}>
                <Label>Theo môn học</Label>
                {data.courses.map((course) => (
                  <View key={course.course_id ?? "unassigned"} style={{ borderBottomWidth: 1, borderColor: C.stroke, paddingVertical: 9, gap: 5 }}>
                    <View style={{ flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
                      <Text style={{ color: C.ink, fontWeight: "800" }}>{course.course_title ?? "Chưa thuộc môn học"}</Text>
                      {course.course_id && !course.course_exists && <Text style={{ color: C.muted, fontSize: 12 }}>Đã xóa môn học</Text>}
                    </View>
                    <Text style={{ color: C.muted }}>{numberFormat.format(course.attempt_count)} lượt đã nộp · {numberFormat.format(course.correct_count)}/{numberFormat.format(course.question_count)} câu đúng · {percent(course.accuracy)}</Text>
                  </View>
                ))}
                {state.status === "ready" && !!state.moreError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{state.moreError}</Text>}
                {state.status === "ready" && data.has_more_courses && (
                  <Action
                    title={state.loadingMore ? "Đang tải thêm…" : state.moreError ? "Thử tải thêm môn học" : "Xem thêm môn học"}
                    onPress={() => load(state)}
                    disabled={state.loadingMore}
                    secondary
                  />
                )}
              </Card>
            </>
          )}
        </View>
      )}
    </Shell>
  );
}

function ProgressTotals({ data }: { data: PracticeProgress }) {
  const metrics = [
    { label: "Tổng lượt đã nộp", value: numberFormat.format(data.attempt_count), tint: C.lavender },
    { label: "Lượt làm bộ gốc", value: numberFormat.format(data.original_count), tint: C.softMint },
    { label: "Lượt ôn câu sai", value: numberFormat.format(data.review_count), tint: C.softPeach },
    { label: "Tỉ lệ trả lời đúng", value: percent(data.accuracy), tint: C.softYellow },
  ];
  return (
    <View style={{ gap: 9 }}>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        {metrics.map(({ label, value, tint }) => (
          <Card key={label} tint={tint} style={{ flexBasis: 127, flexGrow: 1, gap: 6 }}>
            <Text style={{ color: C.indigo, fontSize: 26, fontWeight: "900" }}>{value}</Text>
            <Text style={{ color: C.ink, fontWeight: "700" }}>{label}</Text>
          </Card>
        ))}
      </View>
      <Text style={{ color: C.muted }}>
        {numberFormat.format(data.correct_count)}/{numberFormat.format(data.question_count)} câu đúng từ tất cả lượt đã nộp.
      </Text>
    </View>
  );
}

function ResultRow({ attempt, latest, onOpen }: { attempt: PracticeSummary; latest: boolean; onOpen: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Xem kết quả ${attempt.quiz_title}`}
      onPress={onOpen}
      style={{ gap: 5, padding: 12, backgroundColor: latest ? C.softMint : C.white, borderRadius: 14, borderWidth: 1, borderColor: C.stroke }}
    >
      {latest && <Text style={{ color: C.indigo, fontWeight: "800", fontSize: 12 }}>Lượt gần nhất</Text>}
      <Text style={{ color: C.ink, fontWeight: "800" }}>{attempt.quiz_title}</Text>
      <Text style={{ color: C.muted }}>{attempt.course_title ?? "Chưa thuộc môn học"} · {attempt.source_attempt_id ? "Ôn câu sai" : "Bộ câu hỏi gốc"}</Text>
      <Text style={{ color: C.indigo, fontWeight: "700" }}>{attempt.correct_count}/{attempt.question_count} câu đúng · {percent(attempt.score)}</Text>
      <Text style={{ color: C.muted }}>{new Date(attempt.submitted_at).toLocaleString("vi-VN")}</Text>
    </Pressable>
  );
}
