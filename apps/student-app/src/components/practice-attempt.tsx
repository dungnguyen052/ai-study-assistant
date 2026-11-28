import { useNavigation, usePreventRemove } from "expo-router/react-navigation";
import { useEffect, useReducer, useRef, useState } from "react";
import { Modal, Platform, Pressable, ScrollView, Text, View } from "react-native";
import { ApiError } from "../lib/api";
import { loadWithTimeout } from "../lib/load";
import {
  buildPracticeAnswers, practiceApi, practiceErrorMessage, updatePracticeRun,
  type PracticeResult, type PracticeRun, type RunAction, type StartedAttempt,
} from "../lib/practice";
import { C } from "../theme/tokens";
import { Action, Card, Label, Pill } from "./ui";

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

  return (
    <Card style={{ maxWidth: 720, gap: 16 }}>
      <Label>{attempt.quiz_title}</Label>
      {attempt.source_attempt_id && <Text style={{ color: C.muted }}>Lượt ôn câu sai</Text>}
      <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <Pill tint={C.lavender}>Câu {run.index + 1}/{questions.length}</Pill>
        <Text style={{ color: C.muted, fontWeight: "700" }}>Đã trả lời {answered}/{questions.length}</Text>
      </View>
      <View style={{ height: 7, backgroundColor: C.canvas, borderRadius: 8 }}>
        <View style={{ height: 7, width: `${100 * answered / questions.length}%`, backgroundColor: C.indigo, borderRadius: 8 }} />
      </View>
      <ScrollView horizontal contentContainerStyle={{ gap: 6 }} keyboardShouldPersistTaps="handled">
        {questions.map((item, index) => {
          const selected = run.index === index;
          const filled = run.selections[item.id] !== undefined;
          return (
            <Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`Câu ${index + 1}, ${filled ? "đã trả lời" : "chưa trả lời"}`}
              aria-selected={selected} accessibilityState={{ selected }} disabled={busy !== null} onPress={() => dispatch({ type: "go", index })}
              style={{ minWidth: 44, minHeight: 44, alignItems: "center", justifyContent: "center", borderRadius: 10,
                paddingHorizontal: 8, borderWidth: selected ? 2 : 1, borderColor: selected ? C.indigo : C.stroke,
                backgroundColor: filled ? C.softMint : C.white }}>
              <Text style={{ color: C.indigo, fontWeight: "800" }}>{index + 1}{filled ? " ✓" : ""}</Text>
            </Pressable>
          );
        })}
      </ScrollView>
      <Text style={{ color: C.ink, fontSize: 22, lineHeight: 30, fontWeight: "900" }}>{question.prompt}</Text>
      {question.options.map((option, index) => {
        const selected = run.selections[question.id] === option.id;
        const letter = "ABCDEF"[index];
        const locked = busy !== null || run.submission !== null;
        return (
          <Pressable key={option.id} accessibilityRole="radio" accessibilityLabel={`${letter}. ${option.text}`}
            aria-checked={selected} accessibilityState={{ checked: selected, disabled: locked }} disabled={locked}
            onPress={() => dispatch({ type: "select", optionId: option.id })}
            style={{ flexDirection: "row", alignItems: "center", gap: 14, padding: 14, borderRadius: 14,
              borderWidth: selected ? 2 : 1, borderColor: selected ? C.indigo : C.stroke, backgroundColor: selected ? C.lavender : C.white }}>
            <Text style={{ width: 24, color: C.indigo, fontWeight: "900" }}>{letter}</Text>
            <Text style={{ color: C.ink, flex: 1 }}>{option.text}</Text>
          </Pressable>
        );
      })}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        <Action title="Câu trước" secondary disabled={run.index === 0 || busy !== null} onPress={() => dispatch({ type: "go", index: run.index - 1 })} />
        <Action title="Câu tiếp theo" secondary disabled={run.index === questions.length - 1 || busy !== null} onPress={() => dispatch({ type: "go", index: run.index + 1 })} />
      </View>
      {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        <Action title={busy === "submit" ? "Đang nộp bài…" : run.submission ? "Thử nộp lại" : "Nộp bài"} disabled={busy !== null} onPress={requestSubmit} />
        <Action title={busy === "exit" ? "Đang thoát…" : "Thoát bài"} secondary disabled={busy !== null} onPress={() => setDialog("exit")} />
      </View>
      <Text style={{ color: C.muted, lineHeight: 19 }}>
        {run.submission ? "Bạn có thể thử nộp lại với các đáp án đã chọn." : "Đáp án được giữ trên màn hình này. Lịch sử chỉ lưu bài đã nộp."}
      </Text>
      <Modal visible={dialog !== null} transparent animationType="fade" onRequestClose={closeDialog}>
        <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
          <Card style={{ width: "100%", maxWidth: 480, gap: 12 }}>
            <Label>{dialog === "submit" ? "Nộp bài có câu bỏ trống?" : "Thoát lượt làm?"}</Label>
            <Text style={{ color: C.ink, lineHeight: 21 }}>
              {dialog === "submit" ? `Bạn còn ${remaining} câu chưa trả lời. Các câu này sẽ được tính là sai.` : "Đáp án chưa nộp sẽ bị bỏ. Kết quả máy chủ đã lưu vẫn có trong lịch sử."}
            </Text>
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              {dialog === "submit"
                ? <Action title="Nộp bài có câu bỏ trống" onPress={() => void submit()} />
                : <Action title="Xác nhận thoát bài" onPress={dialog === "navigate" ? leaveScreen : () => void exit()} />}
              <Action title="Quay lại làm bài" secondary onPress={closeDialog} />
            </View>
          </Card>
        </View>
      </Modal>
    </Card>
  );
}
