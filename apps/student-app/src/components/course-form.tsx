import { useRef, useState } from "react";
import { Text, View } from "react-native";
import { Action, Card, Field, Label } from "./ui";
import { C } from "../theme/tokens";
import {
  courseErrorMessage,
  validateCourseInput,
  type CourseInput,
} from "../lib/courses";

type Props = {
  initialValue?: CourseInput;
  onSave: (input: CourseInput) => Promise<void>;
  onCancel: () => void;
};

export function CourseForm({ initialValue, onSave, onCancel }: Props) {
  const [input, setInput] = useState<CourseInput>(
    initialValue ?? { title: "", subject: "", description: "" },
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submitting = useRef(false);

  async function save() {
    if (submitting.current) return;
    const invalid = validateCourseInput(input);
    if (invalid) {
      setError(invalid);
      return;
    }
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      await onSave(input);
    } catch (err) {
      setError(courseErrorMessage(err));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <Card style={{ gap: 12, marginTop: 16 }}>
      <Label>{initialValue ? "Chỉnh sửa môn học" : "Tạo môn học"}</Label>
      <Text style={{ color: C.ink }}>Tên môn học * (tối đa 120 ký tự)</Text>
      <Field
        placeholder="Tên môn học (ví dụ: Giải thuật)"
        value={input.title}
        onChangeText={(title) => setInput((old) => ({ ...old, title }))}
        editable={!busy}
      />
      <Text style={{ color: C.ink }}>Lĩnh vực (tối đa 120 ký tự)</Text>
      <Field
        placeholder="Lĩnh vực (ví dụ: CNTT)"
        value={input.subject}
        onChangeText={(subject) => setInput((old) => ({ ...old, subject }))}
        editable={!busy}
      />
      <Text style={{ color: C.muted, fontSize: 12 }}>
        Để trống lĩnh vực để sử dụng “Cá nhân”.
      </Text>
      <Text style={{ color: C.ink }}>Mô tả (tối đa 2.000 ký tự)</Text>
      <Field
        placeholder="Mô tả môn học (không bắt buộc)"
        value={input.description}
        onChangeText={(description) => setInput((old) => ({ ...old, description }))}
        multiline
        editable={!busy}
      />
      {!!error && (
        <Text accessibilityRole="alert" style={{ color: C.danger }}>
          {error}
        </Text>
      )}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        <Action
          title={busy ? "Đang lưu..." : "Lưu môn học"}
          onPress={save}
          disabled={busy}
        />
        <Action title="Hủy" onPress={onCancel} secondary disabled={busy} />
      </View>
    </Card>
  );
}
