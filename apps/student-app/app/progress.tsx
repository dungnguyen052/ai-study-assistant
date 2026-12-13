import { useCallback, useRef, useState } from "react";
import { useFocusEffect, useRouter } from "expo-router";
import { ActivityIndicator, Pressable, View, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { AttemptRow } from "../src/components/practice-history";
import { PracticeColumns, practiceStyles as s } from "../src/components/practice-ui";
import { Action, Card, Heading, Icon, Label, Pill, Text } from "../src/components/ui";
import { useAuth } from "../src/lib/auth";
import { loadWithTimeout } from "../src/lib/load";
import { practiceApi, practiceErrorMessage, type PracticeProgress } from "../src/lib/practice";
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
  const missed = data ? data.question_count - data.correct_count : 0;

  return (
    <Shell>
      <Heading sub="Chỉ tính những lượt đã nộp trong Luyện tập.">Tiến độ học tập</Heading>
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
              <PracticeColumns aside={<>
                <Card style={{ gap: 14 }}>
                  <Label>Cách tính tỉ lệ đúng</Label>
                  <Text style={s.muted}>{numberFormat.format(data.correct_count)}/{numberFormat.format(data.question_count)} câu đúng từ tất cả lượt đã nộp.</Text>
                  <View style={{ ...s.row, gap: 3 }}>
                    {data.correct_count > 0 && <View style={{ flex: data.correct_count, height: 10, borderRadius: 8, backgroundColor: C.green }} />}
                    {missed > 0 && <View style={{ flex: missed, height: 10, borderRadius: 8, backgroundColor: C.peach }} />}
                  </View>
                  <View style={s.between}>
                    <Text style={s.small}>{numberFormat.format(data.correct_count)} đúng</Text>
                    <Text style={s.small}>{numberFormat.format(missed)} sai hoặc bỏ trống</Text>
                  </View>
                </Card>
                <Card style={{ gap: 12 }}>
                  <Label>Theo môn học</Label>
                  {data.courses.map((course, index) => {
                    const id = course.course_id;
                    const content = <View style={{ flex: 1, gap: 4 }}>
                      <Text style={s.body}>{course.course_title ?? "Chưa thuộc môn học"}</Text>
                      {id && !course.course_exists && <Text style={s.small}>Đã xóa môn học</Text>}
                      <Text style={s.small}>{numberFormat.format(course.attempt_count)} lượt đã nộp · {numberFormat.format(course.correct_count)}/{numberFormat.format(course.question_count)} câu đúng · {percent(course.accuracy)}</Text>
                    </View>;
                    const style = { ...s.row, borderTopWidth: index ? 1 : 0, borderColor: C.stroke, paddingVertical: 9 };
                    return id && course.course_exists ? (
                      <Pressable key={id} accessibilityRole="button" accessibilityHint="Mở môn học"
                        onPress={() => router.push({ pathname: "/course/[id]", params: { id } })}
                        style={({ pressed }) => [style, pressed && { backgroundColor: C.softLavender }]}>
                        {content}
                        <Icon name="chevron-right" size={17} color={C.ink} />
                      </Pressable>
                    ) : <View key={id ?? "unassigned"} style={style}>{content}</View>;
                  })}
                  {state.status === "ready" && !!state.moreError && <Text accessibilityRole="alert" style={{ color: C.danger }}>{state.moreError}</Text>}
                  {state.status === "ready" && data.has_more_courses && (
                    <Action title={state.loadingMore ? "Đang tải thêm…" : state.moreError ? "Thử tải thêm môn học" : "Xem thêm môn học"}
                      onPress={() => load(state)} disabled={state.loadingMore} secondary />
                  )}
                </Card>
              </>}>
                <Card style={{ gap: 6 }}>
                  <View style={s.between}>
                    <Label>{data.attempt_count > recentLimit ? "Kết quả gần đây" : "Lịch sử luyện tập"}</Label>
                    <Pill tint={C.lavender}>{numberFormat.format(data.attempt_count)} lượt</Pill>
                  </View>
                  {data.recent_attempts.map((attempt, index) => (
                    <AttemptRow key={attempt.id} attempt={attempt} progress first={index === 0}
                      latest={attempt.id === data.latest_attempt?.id}
                      onOpen={() => router.push({ pathname: "/practice", params: { attempt_id: attempt.id } })} />
                  ))}
                  {data.attempt_count > recentLimit && <Action title="Xem toàn bộ lịch sử" icon="history" secondary
                    onPress={() => router.push({ pathname: "/practice", params: { history: "1" } })} />}
                </Card>
              </PracticeColumns>
            </>
          )}
        </View>
      )}
    </Shell>
  );
}

function ProgressTotals({ data }: { data: PracticeProgress }) {
  const { width, fontScale } = useWindowDimensions();
  const compact = width < 640;
  const columns = width >= 1050 && fontScale < 1.3 ? 4 : width < 350 || fontScale > 1.5 ? 1 : 2;
  const metrics = [
    { label: "Tổng lượt đã nộp", value: numberFormat.format(data.attempt_count), tint: C.lavender, icon: "list-checks" },
    { label: "Lượt làm bộ gốc", value: numberFormat.format(data.original_count), tint: C.softYellow, icon: "book-open" },
    { label: "Lượt ôn câu sai", value: numberFormat.format(data.review_count), tint: C.softPeach, icon: "rotate-ccw" },
    { label: "Tỉ lệ trả lời đúng", value: percent(data.accuracy), tint: C.softMint, icon: "target" },
  ];
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: compact ? 10 : 14 }}>
      {metrics.map(({ label, value, tint, icon }) => (
        <View key={label} style={{ flexBasis: columns === 4 ? "22%" : columns === 2 ? "46%" : "100%", flexGrow: 1, borderRadius: 19, backgroundColor: tint, padding: compact ? 14 : 20, gap: 6 }}>
          <Text face="heading" style={{ color: C.ink, fontSize: compact ? 25 : 29, fontWeight: "800" }}>{value}</Text>
          <View style={{ ...s.row, gap: 7 }}>
            <Icon name={icon} size={17} color={C.ink} />
            <Text style={{ ...s.small, flexShrink: 1 }}>{label}</Text>
          </View>
        </View>
      ))}
    </View>
  );
}
