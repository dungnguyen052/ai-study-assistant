import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, View } from "react-native";
import { PracticeAttempt, type PracticeNavigationGuard } from "../src/components/practice-attempt";
import { PracticeBank } from "../src/components/practice-bank";
import { PracticeHistory, PracticeResultCard } from "../src/components/practice-history";
import { Shell } from "../src/components/shell";
import { Action, Card, Heading, Text } from "../src/components/ui";
import { useAuth } from "../src/lib/auth";
import { loadWithTimeout } from "../src/lib/load";
import { practiceApi, practiceErrorMessage, type PracticeResult, type StartedAttempt } from "../src/lib/practice";
import { C } from "../src/theme/tokens";

type ResultView = { kind: "result"; result: PracticeResult; origin: "submitted" | "history" | "progress" };

type PracticeView =
  | { kind: "bank" }
  | { kind: "linkedResult" }
  | { kind: "attempt"; attempt: StartedAttempt; returnTo?: ResultView }
  | ResultView
  | { kind: "history" };

type PendingView = { kind: "start" | "result"; id: string };

type WorkspaceProps = {
  token: string;
  courseId?: string;
  attemptId?: string;
  showHistory: boolean;
  onOpenBank: () => void;
  onOpenProgress: () => void;
  onOpenLinkedResult: (id: string) => void;
  setLeaveGuard: (guard: PracticeNavigationGuard | null) => void;
};

function PracticeWorkspace({ token, courseId, attemptId, showHistory, onOpenBank, onOpenProgress, onOpenLinkedResult, setLeaveGuard }: WorkspaceProps) {
  const [view, setView] = useState<PracticeView>({ kind: attemptId ? "linkedResult" : showHistory ? "history" : "bank" });
  const [pending, setPending] = useState<PendingView | null>(null);
  const [error, setError] = useState("");
  const operation = useRef<AbortController | null>(null);

  const show = useCallback((next: PracticeView) => {
    setError("");
    setView(next);
  }, []);

  const loadView = useCallback(async (target: PendingView, load: (signal: AbortSignal) => Promise<PracticeView>) => {
    if (operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    setPending(target);
    setError("");
    try {
      const next = await loadWithTimeout(load, controller.signal);
      if (!controller.signal.aborted) show(next);
    } catch (reason) {
      if (!controller.signal.aborted) setError(practiceErrorMessage(reason));
    } finally {
      if (!controller.signal.aborted) setPending(null);
      if (operation.current === controller) operation.current = null;
    }
  }, [show]);

  function start(quizId: string, returnTo?: ResultView) {
    void loadView({ kind: "start", id: quizId }, async (signal) => ({
      kind: "attempt",
      attempt: await practiceApi.start(quizId, token, signal),
      returnTo,
    }));
  }

  function reviewWrong(resultView: ResultView) {
    const id = resultView.result.id;
    void loadView({ kind: "start", id }, async (signal) => ({
      kind: "attempt",
      attempt: await practiceApi.review(id, token, signal),
      returnTo: resultView,
    }));
  }

  const openResult = useCallback((id: string, origin: "history" | "progress") => {
    void loadView({ kind: "result", id }, async (signal) => ({
      kind: "result",
      result: await practiceApi.getAttempt(id, token, signal),
      origin,
    }));
  }, [loadView, token]);

  useEffect(() => {
    if (attemptId) openResult(attemptId, "progress");
    return () => {
      operation.current?.abort();
      operation.current = null;
    };
  }, [attemptId, openResult]);

  function goToBank() {
    if (attemptId) onOpenBank();
    else show({ kind: "bank" });
  }

  const goToHistory = () => show({ kind: "history" });
  return (
    <View style={{ gap: 14 }}>
      {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
      {pending?.kind === "start" && <View style={{ flexDirection: "row", gap: 8 }}>
        <ActivityIndicator color={C.indigo} />
        <Text accessibilityLiveRegion="polite" style={{ color: C.muted }}>Đang bắt đầu lượt làm…</Text>
      </View>}
      {view.kind === "bank" && <PracticeBank courseId={courseId} onHistory={goToHistory} onOpenProgress={onOpenProgress}
        onOpenResult={(id) => openResult(id, "history")} pending={pending !== null}
        onStart={(quiz) => start(quiz.id)} startingQuizId={pending?.kind === "start" ? pending.id : undefined} />}
      {view.kind === "linkedResult" && attemptId && (
        <Card style={{ maxWidth: 720, gap: 12 }}>
          {error ? <Action title="Thử tải lại bài làm" onPress={() => openResult(attemptId, "progress")} secondary /> : (
            <View style={{ flexDirection: "row", gap: 8 }}>
              <ActivityIndicator color={C.indigo} />
              <Text style={{ color: C.muted }}>Đang tải bài làm…</Text>
            </View>
          )}
          <Action title="Về tiến độ" onPress={onOpenProgress} secondary />
        </Card>
      )}
      {view.kind === "attempt" && <PracticeAttempt
        key={view.attempt.id} attempt={view.attempt} token={token}
        onExit={() => view.returnTo ? show(view.returnTo) : goToBank()}
        onDiscard={() => show(view.returnTo ?? { kind: "bank" })}
        setLeaveGuard={setLeaveGuard}
        onFinished={(result) => {
          if (attemptId) onOpenLinkedResult(result.id);
          else show({ kind: "result", result, origin: "submitted" });
        }}
      />}
      {view.kind === "history" && <PracticeHistory
        token={token} openingId={pending?.kind === "result" ? pending.id : undefined}
        onOpen={(id) => openResult(id, "history")} onBack={goToBank}
      />}
      {view.kind === "result" && <PracticeResultCard
        key={view.result.id} result={view.result} origin={view.origin} starting={pending?.kind === "start"}
        onReviewWrong={() => reviewWrong(view)} onAgain={(id) => start(id, view)}
        onHistory={view.origin === "progress" ? onOpenProgress : goToHistory} onBack={goToBank}
      />}
    </View>
  );
}

export default function Practice() {
  const router = useRouter();
  const { course_id, attempt_id, history } = useLocalSearchParams<{ course_id?: string | string[]; attempt_id?: string | string[]; history?: string }>();
  const courseId = Array.isArray(course_id) ? course_id[0] : course_id;
  const attemptId = Array.isArray(attempt_id) ? attempt_id[0] : attempt_id;
  const { token, demo } = useAuth();
  const leaveGuard = useRef<PracticeNavigationGuard | null>(null);
  const setLeaveGuard = useCallback((guard: PracticeNavigationGuard | null) => { leaveGuard.current = guard; }, []);

  function interceptNavigation(open: () => void) {
    if (leaveGuard.current) leaveGuard.current(open);
    else open();
  }

  return (
    <Shell interceptNavigation={interceptNavigation}>
      {demo || !token ? (
        <Card style={{ gap: 12, maxWidth: 720 }}>
          <Heading>Luyện tập</Heading>
          <Text style={{ color: C.muted }}>Đăng nhập để tạo bộ câu hỏi và lưu kết quả luyện tập.</Text>
          <Action title="Đăng nhập / tạo tài khoản" onPress={() => router.push("/sign-in")} />
        </Card>
      ) : (
        <PracticeWorkspace key={JSON.stringify([token, courseId, attemptId, history])} showHistory={history === "1"} token={token} courseId={courseId} attemptId={attemptId}
          onOpenBank={() => router.replace("/practice")} onOpenProgress={() => router.navigate("/progress")}
          onOpenLinkedResult={(id) => router.replace({ pathname: "/practice", params: { attempt_id: id } })}
          setLeaveGuard={setLeaveGuard} />
      )}
    </Shell>
  );
}
