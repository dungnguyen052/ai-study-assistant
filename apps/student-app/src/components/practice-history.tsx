import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { loadWithTimeout } from "../lib/load";
import { practiceApi, practiceErrorMessage, type PracticeResult, type PracticeSummary } from "../lib/practice";
import { C } from "../theme/tokens";
import { Action, Card, Label } from "./ui";

const pageSize = 10;
const scoreFormat = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });

type HistoryProps = {
  token: string;
  openingId?: string;
  onOpen: (id: string) => void;
  onBack: () => void;
};

export function PracticeHistory({ token, openingId, onOpen, onBack }: HistoryProps) {
  const [items, setItems] = useState<PracticeSummary[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const offset = useRef(0);
  const pending = useRef<AbortController | null>(null);

  const load = useCallback((more = false) => {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    const start = more ? offset.current : 0;
    setLoading(true);
    setError("");
    void loadWithTimeout((signal) => practiceApi.listAttempts(token, { limit: pageSize, offset: start }, signal), controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        offset.current = start + page.items.length;
        setItems((old) => {
          if (!more) return page.items;
          const seen = new Set(old.map(({ id }) => id));
          return [...old, ...page.items.filter(({ id }) => !seen.has(id))];
        });
        setHasMore(page.has_more);
      })
      .catch((reason: unknown) => { if (!controller.signal.aborted) setError(practiceErrorMessage(reason)); })
      .finally(() => {
        if (pending.current === controller) pending.current = null;
        if (!controller.signal.aborted) setLoading(false);
      });
  }, [token]);

  useEffect(() => {
    load();
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [load]);

  return (
    <Card style={{ maxWidth: 720, gap: 14 }}>
      <Label>Lịch sử luyện tập</Label>
      <Action title="Về bộ câu hỏi" onPress={onBack} disabled={!!openingId} secondary />
      {!!error && <>
        <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>
        <Action title="Thử tải lại lịch sử" onPress={() => load(items.length > 0)} disabled={loading} secondary />
      </>}
      {loading && <View style={{ flexDirection: "row", gap: 8 }}>
        <ActivityIndicator color={C.indigo} />
        <Text style={{ color: C.muted }}>Đang tải lịch sử…</Text>
      </View>}
      {!loading && !error && items.length === 0 && <Text style={{ color: C.muted }}>Kết quả sẽ xuất hiện ở đây sau khi bạn nộp bài.</Text>}
      {items.map((item) => (
        <Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`Xem kết quả ${item.quiz_title}`}
          disabled={!!openingId} onPress={() => onOpen(item.id)}
          style={{ gap: 5, padding: 12, borderWidth: 1, borderColor: C.stroke, borderRadius: 14, backgroundColor: C.white }}>
          <Text style={{ color: C.ink, fontWeight: "800" }}>{item.quiz_title}</Text>
          {item.course_title && <Text style={{ color: C.muted }}>{item.course_title}</Text>}
          {item.source_attempt_id && <Text style={{ color: C.muted }}>Lượt ôn câu sai</Text>}
          <Text style={{ color: C.indigo, fontWeight: "700" }}>{item.correct_count}/{item.question_count} đúng · {scoreFormat.format(item.score)}%</Text>
          <Text style={{ color: C.muted }}>{openingId === item.id ? "Đang mở kết quả…" : new Date(item.submitted_at).toLocaleString("vi-VN")}</Text>
        </Pressable>
      ))}
      {hasMore && !error && <Action title="Xem thêm kết quả" onPress={() => load(true)} disabled={loading || !!openingId} secondary />}
    </Card>
  );
}

type ResultProps = {
  result: PracticeResult;
  starting: boolean;
  origin: "submitted" | "history" | "progress";
  onAgain: (quizId: string) => void;
  onReviewWrong: () => void;
  onHistory: () => void;
  onBack: () => void;
};

export function PracticeResultCard({ result, starting, origin, onAgain, onReviewWrong, onHistory, onBack }: ResultProps) {
  const [expanded, setExpanded] = useState(origin !== "submitted");
  const { quiz_id, correct_count, question_count, blank_count } = result;
  const stats = [
    ["Tổng số câu", question_count],
    ["Số câu đúng", correct_count],
    ["Số câu sai", question_count - correct_count - blank_count],
    ["Bỏ trống", blank_count],
  ] as const;

  return (
    <Card tint={C.softMint} style={{ maxWidth: 720, gap: 16 }}>
      <Label>Kết quả luyện tập</Label>
      <Text style={{ color: C.ink, fontSize: 19, fontWeight: "800" }}>{result.quiz_title}</Text>
      {result.course_title && <Text style={{ color: C.muted }}>Môn khi làm · {result.course_title}</Text>}
      <Text style={{ color: C.muted }}>Ngày làm · {new Date(result.started_at).toLocaleString("vi-VN")}</Text>
      {result.source_attempt_id && <Text style={{ color: C.muted }}>Lượt ôn câu sai</Text>}
      <Text style={{ color: C.indigo, fontSize: 44, fontWeight: "900" }}>{scoreFormat.format(result.score)}%</Text>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        {stats.map(([label, value]) => (
          <View key={label} style={{ flexBasis: 132, flexGrow: 1, gap: 4, borderRadius: 12, padding: 10, backgroundColor: C.white }}>
            <Text style={{ color: C.muted }}>{label}</Text>
            <Text style={{ color: C.ink, fontWeight: "800", fontSize: 20 }}>{value}</Text>
          </View>
        ))}
      </View>
      <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Kết quả đã lưu trong lịch sử luyện tập.</Text>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        <Action title={expanded ? "Thu gọn bài làm" : "Xem lại bài làm"} onPress={() => setExpanded(!expanded)} disabled={starting} secondary />
        {correct_count < question_count && <Action title="Ôn lại câu sai" onPress={onReviewWrong} disabled={starting} />}
        {quiz_id && <Action title={starting ? "Đang bắt đầu…" : "Luyện tập lại"} onPress={() => onAgain(quiz_id)} disabled={starting} />}
        <Action title={origin === "progress" ? "Về tiến độ" : origin === "history" ? "Về lịch sử" : "Lịch sử luyện tập"} onPress={onHistory} disabled={starting} secondary />
        <Action title="Về bộ câu hỏi" onPress={onBack} disabled={starting} secondary />
      </View>
      {correct_count === question_count && <Text style={{ color: C.muted }}>Bài này không có câu sai hoặc bỏ trống.</Text>}
      {expanded && <View style={{ gap: 12 }}>
        <Label>Bài làm đã nộp</Label>
        {result.questions.map((question, index) => {
          const selected = question.options.find(({ id }) => id === question.selected_option_id);
          const correct = question.options.find(({ id }) => id === question.correct_option_id);
          const status = question.selected_option_id === null ? "Bỏ trống" : question.is_correct ? "Đúng" : "Sai";
          return (
            <Card key={question.id} style={{ gap: 10 }}>
              <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
                <Label>Câu {index + 1}</Label>
                <Text style={{ color: status === "Sai" ? C.danger : C.indigo, fontWeight: "800" }}>{status}</Text>
              </View>
              <Text style={{ color: C.ink, lineHeight: 22 }}>{question.prompt}</Text>
              <View style={{ gap: 3 }}>
                <Text style={{ color: C.muted, fontWeight: "700" }}>Câu trả lời đã chọn</Text>
                <Text style={{ color: C.ink }}>{selected?.text ?? "Bỏ trống"}</Text>
              </View>
              <View style={{ gap: 3 }}>
                <Text style={{ color: C.muted, fontWeight: "700" }}>Đáp án đúng</Text>
                <Text style={{ color: C.ink }}>{correct?.text}</Text>
              </View>
              {!!question.explanation && <View style={{ gap: 3 }}>
                <Text style={{ color: C.muted, fontWeight: "700" }}>Lời giải</Text>
                <Text style={{ color: C.ink, lineHeight: 22 }}>{question.explanation}</Text>
              </View>}
            </Card>
          );
        })}
      </View>}
    </Card>
  );
}
