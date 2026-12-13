import { useNavigation, usePreventRemove } from "expo-router/react-navigation";
import { useEffect, useReducer, useRef, useState } from "react";
import { Platform, Pressable, ScrollView, View, useWindowDimensions } from "react-native";
import { ApiError } from "../lib/api";
import { loadWithTimeout } from "../lib/load";
import {
  buildPracticeAnswers, practiceApi, practiceErrorMessage, updatePracticeRun,
  type PracticeResult, type PracticeRun, type RunAction, type StartedAttempt,
} from "../lib/practice";
import { C } from "../theme/tokens";
import { Choice, practiceStyles as s } from "./practice-ui";
import { Action, Card, Heading, Icon, IconButton, Pill, Sheet, Text } from "./ui";

export type PracticeNavigationGuard = (open: () => void) => void;

type Props = {
  attempt: StartedAttempt;
  token: string;
  onFinished: (result: PracticeResult) => void;
  onExit: () => void;
  onDiscard: () => void;
  setLeaveGuard: (guard: PracticeNavigationGuard | null) => void;
};

export function PracticeAttempt({ attempt, token, onFinished, onExit, onDiscard, setLeaveGuard }: Props) {
  const navigation = useNavigation();
  const { width } = useWindowDimensions();
  const { questions } = attempt;
  const [run, dispatch] = useReducer(
    (state: PracticeRun, action: RunAction) => updatePracticeRun(state, action, questions),
    { index: 0, selections: {}, submission: null },
  );
  const [dialog, setDialog] = useState<"submit" | "exit" | "navigate" | null>(null);
  const [busy, setBusy] = useState<"submit" | "exit" | null>(null);
  const [error, setError] = useState("");
  const [finished, setFinished] = useState(false);
  const operation = useRef<AbortController | null>(null);
  const leaveAction = useRef<(() => void) | null>(null);
  const afterFinish = useRef<(() => void) | null>(null);

  useEffect(() => () => operation.current?.abort(), []);

  const question = questions[run.index];
  const answered = Object.keys(run.selections).length;
  const remaining = questions.length - answered;
  const protectDraft = !finished && (answered > 0 || run.submission !== null);

  usePreventRemove(protectDraft, ({ data }) => {
    if (operation.current) return;
    leaveAction.current = () => navigation.dispatch(data.action);
    setDialog("navigate");
  });

  useEffect(() => {
    if (!protectDraft) return;
    setLeaveGuard((open) => {
      if (operation.current) return;
      leaveAction.current = open;
      setDialog("navigate");
    });
    return () => setLeaveGuard(null);
  }, [protectDraft, setLeaveGuard]);

  useEffect(() => {
    if (Platform.OS !== "web" || !protectDraft) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = "";
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [protectDraft]);

  useEffect(() => {
    if (!finished) return;
    const next = afterFinish.current;
    afterFinish.current = null;
    next?.();
  }, [finished]);

  function finish(next: () => void) {
    afterFinish.current = next;
    setFinished(true);
  }

  function closeDialog() {
    leaveAction.current = null;
    setDialog(null);
  }

  function leaveScreen() {
    const action = leaveAction.current;
    closeDialog();
    if (action) finish(() => {
      void practiceApi.abandon(attempt.id, token).catch(() => {});
      onDiscard();
      action();
    });
  }

  async function submit() {
    if (operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    const payload = run.submission ?? buildPracticeAnswers(questions, run.selections);
    dispatch({ type: "submit", answers: payload });
    setDialog(null);
    setError("");
    setBusy("submit");
    try {
      const result = await loadWithTimeout((signal) => practiceApi.submit(attempt.id, payload, token, signal), controller.signal);
      if (!controller.signal.aborted) finish(() => onFinished(result));
    } catch (reason) {
      if (!controller.signal.aborted) setError(practiceErrorMessage(reason));
    } finally {
      if (!controller.signal.aborted) setBusy(null);
      operation.current = null;
    }
  }

  async function exit() {
    if (operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    setDialog(null);
    setError("");
    setBusy("exit");
    try {
      await loadWithTimeout((signal) => practiceApi.abandon(attempt.id, token, signal), controller.signal);
      if (!controller.signal.aborted) finish(onExit);
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof ApiError && reason.status === 404) {
        finish(onExit);
      } else if (reason instanceof ApiError && reason.status === 409) {
        // The previous submission may have committed before its connection dropped.
        try {
          const result = await loadWithTimeout((signal) => practiceApi.getAttempt(attempt.id, token, signal), controller.signal);
          if (!controller.signal.aborted) finish(() => onFinished(result));
        } catch (loadError) {
          if (!controller.signal.aborted) setError(practiceErrorMessage(loadError));
        }
      } else {
        setError(practiceErrorMessage(reason));
      }
    } finally {
      if (!controller.signal.aborted) setBusy(null);
      operation.current = null;
    }
  }

  function requestSubmit() {
    if (operation.current) return;
    if (!run.submission && remaining > 0) setDialog("submit");
    else void submit();
  }

  if (!question) {
    return <Card style={{ gap: 12 }}>
      <Text accessibilityRole="alert" style={{ color: C.danger }}>Lượt làm không có câu hỏi.</Text>
      <Action title="Về bộ câu hỏi" onPress={onExit} secondary />
    </Card>;
  }

  const last = run.index === questions.length - 1;
  return (
    <View style={{ width: "100%", maxWidth: 860, alignSelf: "center" }}>
      <View style={{ flexDirection: "row", gap: 12 }}>
        <View style={{ flex: 1 }}><Heading sub={attempt.quiz_title}>Luyện tập</Heading></View>
        <IconButton name="x" label="Đóng lượt luyện tập" outlined onPress={() => setDialog("exit")} disabled={busy !== null} />
      </View>
      <Card style={{ gap: width < 640 ? 14 : 20 }}>
        <View style={s.between}>
          <Pill tint={C.softMint}>{attempt.source_attempt_id ? "Lượt ôn câu sai" : "Bài gốc"}</Pill>
          <Text style={s.small} accessibilityLiveRegion="polite">Đã trả lời {answered}/{questions.length}</Text>
        </View>
        <View style={s.progress} accessibilityRole="progressbar" accessibilityLabel="Số câu đã trả lời"
          accessibilityValue={{ min: 0, max: questions.length, now: answered }}>
          <View style={{ flex: 1, width: `${100 * answered / questions.length}%`, backgroundColor: C.indigo, borderRadius: 8 }} />
        </View>
        <View style={s.row}>
          <ScrollView horizontal style={{ flex: 1 }} contentContainerStyle={{ gap: 9 }} keyboardShouldPersistTaps="handled">
            {questions.map((item, index) => {
              const selected = run.index === index;
              const filled = run.selections[item.id] !== undefined;
              return (
                <Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`Câu ${index + 1}, ${filled ? "đã trả lời" : "chưa trả lời"}`}
                  aria-selected={selected} accessibilityState={{ selected }} disabled={busy !== null} onPress={() => dispatch({ type: "go", index })}
                  style={({ pressed }) => ({
                    ...s.row, minWidth: 44, minHeight: 44, gap: 4, justifyContent: "center", borderRadius: 12, paddingHorizontal: 8,
                    borderWidth: selected ? 2 : 1, borderColor: selected ? C.indigo : C.border,
                    backgroundColor: selected || pressed ? C.softLavender : filled ? C.softMint : C.white,
                  })}>
                  <Text style={{ ...s.body, color: selected ? C.indigo : C.ink }}>{index + 1}</Text>
                  {filled && <Icon name="check" color={C.green} size={14} />}
                </Pressable>
              );
            })}
          </ScrollView>
          <Text style={s.small}>Câu {run.index + 1}/{questions.length}</Text>
        </View>
        <Text face="heading" accessibilityRole="header" style={{ color: C.ink, fontSize: width < 600 ? 21 : 24, lineHeight: 31, fontWeight: "800" }}>{question.prompt}</Text>
        <View accessibilityRole="radiogroup" accessibilityLabel={question.prompt} style={{ flexDirection: "row", flexWrap: "wrap", gap: width < 600 ? 12 : 17 }}>
          {question.options.map((option, index) => (
            <Choice key={option.id} text={option.text} index={index} selected={run.selections[question.id] === option.id}
              disabled={busy !== null || run.submission !== null} onPress={() => dispatch({ type: "select", optionId: option.id })} />
          ))}
        </View>
        {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
        <View style={s.between}>
          {run.index === 0
            ? <Action title={busy === "exit" ? "Đang thoát…" : "Thoát bài"} tone="quiet" disabled={busy !== null} onPress={() => setDialog("exit")} />
            : <Action title="Câu trước" icon="arrow-left" secondary compact disabled={busy !== null} onPress={() => dispatch({ type: "go", index: run.index - 1 })} />}
          <View style={s.actions}>
            <Action title={busy === "submit" ? "Đang nộp bài…" : run.submission ? "Thử nộp lại" : "Nộp bài"}
              compact icon={last || run.submission ? "check" : undefined} tone={!last && !run.submission ? "quiet" : "primary"}
              disabled={busy !== null} onPress={requestSubmit} />
            {!last && <Action title="Câu tiếp" accessibilityLabel="Câu tiếp theo" icon="arrow-right" compact disabled={busy !== null} onPress={() => dispatch({ type: "go", index: run.index + 1 })} />}
          </View>
        </View>
        <View style={{ ...s.panel, backgroundColor: C.softMint }}>
          <Text style={{ ...s.muted, color: C.green }}>{run.submission ? "Bạn có thể thử nộp lại với các đáp án đã chọn." : "Kết quả sẽ được lưu vào Tiến độ sau khi nộp."}</Text>
        </View>
      </Card>
      {dialog && (
        <Sheet title={dialog === "submit" ? "Nộp bài có câu bỏ trống?" : "Thoát lượt làm?"} onClose={closeDialog}>
          <Text style={s.muted}>
            {dialog === "submit" ? `Bạn còn ${remaining} câu chưa trả lời. Các câu này sẽ được tính là sai.` : "Đáp án chưa nộp sẽ bị bỏ. Kết quả máy chủ đã lưu vẫn có trong lịch sử."}
          </Text>
          <View style={s.actions}>
            {dialog === "submit"
              ? <Action title="Nộp bài có câu bỏ trống" onPress={() => void submit()} />
              : <Action title="Xác nhận thoát bài" tone="danger" onPress={dialog === "navigate" ? leaveScreen : () => void exit()} />}
            <Action title="Quay lại làm bài" secondary onPress={closeDialog} />
          </View>
        </Sheet>
      )}
    </View>
  );
}
