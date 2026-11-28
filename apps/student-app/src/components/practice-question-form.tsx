import { useRef, useState } from "react";
import { KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Text, View } from "react-native";
import { validateQuestionInput, type QuestionInput, type QuizQuestion } from "../lib/practice";
import { C } from "../theme/tokens";
import { Action, Card, Field, Label } from "./ui";

type Props = {
  question?: QuizQuestion;
  busy: boolean;
  disabled: boolean;
  serverError: string;
  onSave: (input: QuestionInput) => void;
  onCancel: () => void;
};

type DraftOption = { key: number; text: string };
type DraftChoices = { options: DraftOption[]; correctKey: number };
const letters = "ABCDEF";

export function PracticeQuestionForm({ question, busy, disabled, serverError, onSave, onCancel }: Props) {
  const [prompt, setPrompt] = useState(question?.prompt ?? "");
  const [explanation, setExplanation] = useState(question?.explanation ?? "");
  const [{ options, correctKey }, setChoices] = useState<DraftChoices>(() => ({
    options: question ? question.options.map((option, key) => ({ key, text: option.text })) : [{ key: 0, text: "" }, { key: 1, text: "" }],
    correctKey: question?.options.findIndex((option) => option.id === question.correct_option_id) ?? -1,
  }));
  const nextKey = useRef(options.length);
  const [validationError, setValidationError] = useState("");
  const locked = busy || disabled;

  function addOption() {
    if (locked || options.length >= letters.length) return;
    const key = nextKey.current++;
    setChoices((current) => current.options.length < letters.length
      ? { ...current, options: [...current.options, { key, text: "" }] }
      : current);
  }

  function removeOption(key: number) {
    if (locked || options.length <= 2) return;
    setChoices((current) => current.options.length > 2 ? {
      options: current.options.filter((option) => option.key !== key),
      correctKey: current.correctKey === key ? -1 : current.correctKey,
    } : current);
  }

  function save() {
    if (locked) return;
    const input: QuestionInput = {
      prompt: prompt.trim(),
      options: options.map((option) => option.text.trim()),
      correct_option_index: options.findIndex((option) => option.key === correctKey),
      explanation: explanation.trim() || null,
    };
    const error = validateQuestionInput(input);
    setValidationError(error ?? "");
    if (!error) onSave(input);
  }

  return (
    <Modal visible transparent animationType="fade" onRequestClose={onCancel}>
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined} style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 16 }}>
        <Card style={{ width: "100%", maxWidth: 620, maxHeight: "94%" }}>
          <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ gap: 12 }}>
            <Label>{question ? "Chỉnh sửa câu hỏi" : "Thêm câu hỏi"}</Label>
            <Field placeholder="Nội dung câu hỏi" value={prompt} onChangeText={setPrompt} multiline editable={!locked} />
            <Text style={{ color: C.muted }}>Nhập 2–6 phương án và chọn một đáp án đúng.</Text>
            {options.map((option, index) => {
              const letter = letters[index];
              const checked = option.key === correctKey;
              return (
                <View key={option.key} style={{ padding: 10, borderRadius: 14, backgroundColor: C.canvas, gap: 8 }}>
                  <Field placeholder={`Phương án ${letter}`} value={option.text} onChangeText={(text) => setChoices((current) => ({
                    ...current,
                    options: current.options.map((item) => item.key === option.key ? { ...item, text } : item),
                  }))} editable={!locked} />
                  <View style={{ flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <Pressable
                      accessibilityRole="radio"
                      accessibilityLabel={`Đáp án đúng ${letter}`}
                      aria-checked={checked}
                      accessibilityState={{ checked, disabled: locked }}
                      onPress={() => setChoices((current) => ({ ...current, correctKey: option.key }))}
                      disabled={locked}
                      style={{ borderRadius: 12, borderWidth: 1, borderColor: checked ? C.indigo : C.stroke, backgroundColor: checked ? C.softMint : C.white, minHeight: 44, justifyContent: "center", paddingHorizontal: 12 }}
                    >
                      <Text style={{ color: C.indigo, fontWeight: "700" }}>{checked ? "● Đáp án đúng" : "○ Chọn đáp án đúng"}</Text>
                    </Pressable>
                    {options.length > 2 && <Action title={`Bỏ phương án ${letter}`} onPress={() => removeOption(option.key)} secondary disabled={locked} />}
                  </View>
                </View>
              );
            })}
            {options.length < letters.length && <Action title="Thêm phương án" onPress={addOption} secondary disabled={locked} />}
            <Field placeholder="Giải thích (không bắt buộc)" value={explanation} onChangeText={setExplanation} multiline editable={!locked} />
            {!!(validationError || serverError) && <Text accessibilityRole="alert" style={{ color: C.danger }}>{validationError || serverError}</Text>}
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
              <Action title={busy ? "Đang lưu…" : "Lưu câu hỏi"} onPress={save} disabled={locked} />
              <Action title="Hủy" onPress={onCancel} secondary disabled={busy} />
            </View>
          </ScrollView>
        </Card>
      </KeyboardAvoidingView>
    </Modal>
  );
}
