import { useRef, useState, type RefObject } from "react";
import { View } from "react-native";
import { Action, Field, Sheet, Text } from "./ui";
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

export function CourseForm(props: Props) {
  const submitting = useRef(false);
  return (
    <Sheet title={props.initialValue ? "Chỉnh sửa môn học" : "Thêm môn học"}
      onClose={() => { if (!submitting.current) props.onCancel(); }}>
      <CourseFormFields {...props} submitting={submitting} />
    </Sheet>
  );
}

// Edit in the existing management sheet to avoid replacing an open native modal.
export function CourseFormFields({ initialValue, onSave, onCancel, submitting }: Props & { submitting: RefObject<boolean> }) {
  const [input, setInput] = useState<CourseInput>(
    initialValue ?? { title: "", subject: "", description: "" },
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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
    <>
      <Field
        label="Tên môn học * (tối đa 120 ký tự)"
        placeholder="Tên môn học (ví dụ: Giải thuật)"
        value={input.title}
        onChangeText={(title) => setInput((old) => ({ ...old, title }))}
        editable={!busy}
      />
      <Field
        label="Lĩnh vực (tối đa 120 ký tự)"
        placeholder="Lĩnh vực (ví dụ: CNTT)"
        value={input.subject}
        onChangeText={(subject) => setInput((old) => ({ ...old, subject }))}
        editable={!busy}
      />
      <Text style={{ color: C.muted, fontSize: 12 }}>
        Để trống lĩnh vực để sử dụng “Cá nhân”.
      </Text>
      <Field
        label="Mô tả (tối đa 2.000 ký tự)"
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
          icon="check"
          onPress={save}
          disabled={busy}
        />
        <Action title="Hủy" onPress={onCancel} secondary disabled={busy} />
      </View>
    </>
  );
}
