import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, View, useWindowDimensions } from "react-native";
import { loadWithTimeout } from "../lib/load";
import { practiceApi, practiceErrorMessage, type PracticeResult, type PracticeSummary } from "../lib/practice";
import { C } from "../theme/tokens";
import { ResultSummary, ReviewStatus, practiceStyles as s } from "./practice-ui";
import { Action, Card, Heading, Icon, Label, Text } from "./ui";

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
    <View style={s.centered}>
      <View style={s.between}>
        <Heading>Lịch sử luyện tập</Heading>
        <Action title="Về bộ câu hỏi" icon="arrow-left" onPress={onBack} disabled={!!openingId} secondary compact />
      </View>
      <Card>
      {!!error && <>
        <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>
        <Action title="Thử tải lại lịch sử" onPress={() => load(items.length > 0)} disabled={loading} secondary />
      </>}
      {loading && <View style={{ flexDirection: "row", gap: 8 }}>
        <ActivityIndicator color={C.indigo} />
        <Text style={{ color: C.muted }}>Đang tải lịch sử…</Text>
      </View>}
      {!loading && !error && items.length === 0 && <Text style={{ color: C.muted }}>Kết quả sẽ xuất hiện ở đây sau khi bạn nộp bài.</Text>}
      {items.map((item, index) => (
        <AttemptRow key={item.id} attempt={item} first={index === 0} opening={openingId === item.id}
          disabled={!!openingId} onOpen={() => onOpen(item.id)} />
      ))}
      {hasMore && !error && <Action title="Xem thêm kết quả" onPress={() => load(true)} disabled={loading || !!openingId} secondary />}
      </Card>
    </View>
  );
}

export function AttemptRow({ attempt, disabled, opening, first, progress, latest, onOpen }: {
  attempt: PracticeSummary; disabled?: boolean; opening?: boolean; first?: boolean; progress?: boolean; latest?: boolean; onOpen: () => void;
}) {
  const review = !!attempt.source_attempt_id;
  const { width } = useWindowDimensions();
  const compact = width < 640;
  const kind = review ? "Ôn câu sai" : "Bài gốc";
  const time = new Date(attempt.submitted_at).toLocaleString("vi-VN", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
  const result = `${attempt.correct_count}/${attempt.question_count} ${progress ? "câu đúng" : "đúng"} · ${scoreFormat.format(attempt.score)}%`;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`Xem kết quả ${attempt.quiz_title}`}
      accessibilityHint={`${latest ? "Lượt gần nhất. " : ""}${kind}, ${time}, ${result}`}
      disabled={disabled} onPress={onOpen} style={({ pressed }) => ({
        ...s.row, borderTopWidth: first ? 0 : 1, borderColor: C.stroke, paddingVertical: 14,
        backgroundColor: pressed ? C.softLavender : C.white,
      })}>
      <View style={{ width: compact ? 39 : 44, height: compact ? 39 : 44, borderRadius: 14, alignItems: "center", justifyContent: "center", backgroundColor: review ? C.softMint : C.lavender }}>
        <Icon name={review ? "rotate-ccw" : "book-open"} color={review ? C.green : C.indigo} size={20} />
      </View>
      <View style={{ flex: 1, gap: 3 }}>
        <Text style={s.body}>{attempt.quiz_title}</Text>
        <Text style={s.small}>{opening ? "Đang mở kết quả…" : `${kind} · ${time}`}</Text>
        {!!attempt.course_title && <Text style={s.small}>{attempt.course_title}</Text>}
        {compact && <Text style={{ ...s.small, color: C.indigo, fontWeight: "800" }}>{result}</Text>}
      </View>
      {!compact && <Text style={{ ...s.body, color: C.indigo }}>{result}</Text>}
      <Icon name="chevron-right" size={16} color={C.ink} />
    </Pressable>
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
  const [expanded, setExpanded] = useState(true);
  const { quiz_id, correct_count, question_count, blank_count } = result;
  const wrong = question_count - correct_count;
  return (
    <View style={s.centered}>
      <View style={{ alignSelf: "flex-start" }}>
        <Action title={origin === "progress" ? "Về tiến độ" : origin === "history" ? "Về lịch sử" : "Lịch sử luyện tập"}
          icon="chevron-left" onPress={onHistory} disabled={starting} tone="quiet" />
      </View>
      <ResultSummary kind={result.source_attempt_id ? "Lượt ôn câu sai" : "Bài gốc"} title={result.quiz_title}
        correct={correct_count} total={question_count} score={result.score}>
        <Text style={s.small}>{[result.course_title, new Date(result.started_at).toLocaleString("vi-VN")].filter(Boolean).join(" · ")}</Text>
        <Text style={{ ...s.small, color: C.ink }}>Đúng {correct_count} · Sai {wrong - blank_count} · Bỏ trống {blank_count}</Text>
        <Text accessibilityLiveRegion="polite" style={{ ...s.small, color: C.green }}>Kết quả đã lưu trong lịch sử luyện tập.</Text>
        {wrong === 0 && <Text style={s.muted}>Bài này không có câu sai hoặc bỏ trống.</Text>}
        <View style={s.actions}>
          {wrong > 0 && <Action title={`Ôn ${wrong} câu${blank_count ? "" : " sai"}`} accessibilityLabel="Ôn lại câu sai"
            icon="rotate-ccw" compact onPress={onReviewWrong} disabled={starting} />}
          {quiz_id && <Action title={starting ? "Đang bắt đầu…" : "Làm lại cả bài"} accessibilityLabel="Luyện tập lại"
            icon="refresh-cw" compact onPress={() => onAgain(quiz_id)} secondary={wrong > 0} disabled={starting} />}
          <Action title="Về bộ câu hỏi" onPress={onBack} disabled={starting} tone="quiet" />
        </View>
      </ResultSummary>
      <View style={s.between}>
        <Label>{expanded ? "Bài làm đã nộp" : "Xem lại từng câu"}</Label>
        <Action title={expanded ? "Thu gọn bài làm" : "Xem lại bài làm"} icon={expanded ? "chevron-up" : "chevron-down"}
          onPress={() => setExpanded(!expanded)} compact disabled={starting} secondary />
      </View>
      {expanded && result.questions.map((question, index) => {
        const selected = question.options.find(({ id }) => id === question.selected_option_id);
        const correct = question.options.find(({ id }) => id === question.correct_option_id);
        return (
          <Card key={question.id} style={{ gap: 10 }}>
            <View style={s.row}>
              <View style={{ flex: 1, gap: 4 }}>
                <Text style={s.small}>Câu {index + 1}</Text>
                <Text style={s.body}>{question.prompt}</Text>
              </View>
              <ReviewStatus correct={question.is_correct} blank={question.selected_option_id === null} />
            </View>
            {!question.is_correct && <Text style={{ ...s.muted, color: C.danger }}>Bạn chọn · {selected?.text ?? "Bỏ trống"}</Text>}
            <Text style={{ ...s.body, color: C.green }}>Đáp án · {correct?.text}</Text>
            {!!question.explanation && <Text style={s.muted}>{question.explanation}</Text>}
          </Card>
        );
      })}
    </View>
  );
}
