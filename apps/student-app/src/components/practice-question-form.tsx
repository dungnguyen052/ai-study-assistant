import { useRef, useState } from "react";
import { Pressable, View } from "react-native";
import { validateQuestionInput, type QuestionInput, type QuizQuestion } from "../lib/practice";
import { C } from "../theme/tokens";
import { practiceStyles as s } from "./practice-ui";
import { Action, Field, Icon, IconButton, Sheet, Text } from "./ui";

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
    <Sheet title={question ? "Chỉnh sửa câu hỏi" : "Thêm câu hỏi"} onClose={onCancel}>
      <Field label="Nội dung câu hỏi" placeholder="Nội dung câu hỏi" value={prompt} onChangeText={setPrompt}
        multiline editable={!locked} style={{ minHeight: 66 }} />
      <View style={s.between}>
        <Text style={s.small}>Từ 2 đến 6 phương án</Text>
        <IconButton label="Thêm phương án" name="plus" outlined onPress={addOption} disabled={locked || options.length >= letters.length} />
      </View>
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
        {options.map((option, index) => {
          const label = `Phương án ${letters[index]}`;
          return (
            <View key={option.key} style={{ flexGrow: 1, flexShrink: 1, flexBasis: 130, gap: 3 }}>
              <View style={s.between}>
                <Text style={s.small}>{label}</Text>
                {options.length > 2 && <IconButton label={`Bỏ phương án ${letters[index]}`} name="minus" disabled={locked} onPress={() => removeOption(option.key)} />}
              </View>
              <Field placeholder={label} value={option.text} onChangeText={(text) => setChoices((current) => ({
                ...current,
                options: current.options.map((item) => item.key === option.key ? { ...item, text } : item),
              }))} editable={!locked} />
            </View>
          );
        })}
      </View>
      <Text style={s.body}>Đáp án đúng</Text>
      <View style={s.actions} accessibilityRole="radiogroup" accessibilityLabel="Đáp án đúng">
        {options.map(({ key }, index) => {
          const checked = key === correctKey;
          return (
            <Pressable key={key} accessibilityRole="radio" accessibilityLabel={`Đáp án đúng ${letters[index]}`}
              aria-checked={checked} accessibilityState={{ checked, disabled: locked }} disabled={locked}
              onPress={() => setChoices((current) => ({ ...current, correctKey: key }))}
              style={({ pressed }) => ({
                ...s.row, borderRadius: 12, borderWidth: 1, borderColor: checked ? C.green : C.border, minHeight: 44,
                backgroundColor: checked ? C.softMint : pressed ? C.mist : C.white, justifyContent: "center", paddingHorizontal: 13,
              })}>
              <Icon name={checked ? "circle-check" : "circle"} size={17} color={checked ? C.green : C.muted} />
              <Text style={{ ...s.body, color: checked ? C.green : C.ink }}>{letters[index]}</Text>
            </Pressable>
          );
        })}
      </View>
      <Field label="Giải thích" placeholder="Giải thích (không bắt buộc)" value={explanation} onChangeText={setExplanation}
        multiline editable={!locked} style={{ minHeight: 76 }} />
      {!!(validationError || serverError) && <Text accessibilityRole="alert" style={{ color: C.danger }}>{validationError || serverError}</Text>}
      <View style={s.actions}>
        <Action title={busy ? "Đang lưu…" : "Lưu câu hỏi"} icon="check" onPress={save} disabled={locked} />
        <Action title="Hủy" onPress={onCancel} secondary disabled={busy} />
      </View>
    </Sheet>
  );
}
