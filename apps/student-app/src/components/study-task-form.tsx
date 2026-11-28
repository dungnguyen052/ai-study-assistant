import { useState } from "react";
import { Text, View } from "react-native";
import { C } from "../theme/tokens";
import { CoursePicker } from "./course-picker";
import { Action, Card, Field, Label } from "./ui";

export type StudyTaskCourses =
  | { status: "loading" | "error" }
  | { status: "ready"; data: { id: string; title: string }[] };

export type StudyTaskDraft = { id?: string; title: string; course_id: string | null; deadlineText: string };

type Props = {
  draft: StudyTaskDraft;
  courses: StudyTaskCourses;
  busy: boolean;
  disabled: boolean;
  error: string;
  onChange: (patch: Partial<StudyTaskDraft>) => void;
  onRetryCourses: () => void;
  onSave: () => void;
  onCancel: () => void;
};

const unassigned = { id: "unassigned", title: "Chưa thuộc môn học" };

export function StudyTaskForm({ draft, courses, busy, disabled, error, onChange, onRetryCourses, onSave, onCancel }: Props) {
  const [pickingCourse, setPickingCourse] = useState(false);
  const courseOptions = courses.status === "ready" ? courses.data : [];
  const courseName = draft.course_id
    ? courseOptions.find((course) => course.id === draft.course_id)?.title ?? "Môn học đã liên kết"
    : unassigned.title;
  const locked = busy || disabled;

  return (
    <Card tint={C.canvas} style={{ gap: 12 }}>
      <Label>{draft.id ? "Sửa nhiệm vụ" : "Thêm nhiệm vụ học tập"}</Label>
      <Field placeholder="Tên nhiệm vụ" value={draft.title} onChangeText={(title) => onChange({ title })} editable={!locked} />
      <Action title={`Môn học: ${courseName}`} onPress={() => setPickingCourse(true)} secondary disabled={locked} />
      <Text style={{ color: C.ink }}>Hạn chót (không bắt buộc)</Text>
      <Field placeholder="DD/MM/YYYY" value={draft.deadlineText} onChangeText={(deadlineText) => onChange({ deadlineText })} editable={!locked} />
      {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        <Action title={busy ? "Đang lưu…" : "Lưu nhiệm vụ"} onPress={onSave} disabled={locked} />
        <Action title="Hủy" onPress={onCancel} secondary disabled={busy} />
      </View>
      <CoursePicker
        visible={pickingCourse && !locked}
        title="Chọn môn học cho nhiệm vụ"
        courses={courseOptions}
        options={[unassigned]}
        loading={courses.status === "loading"}
        error={courses.status === "error" ? "Không thể tải danh sách môn học." : ""}
        onRetry={onRetryCourses}
        onSelect={(id) => {
          onChange({ course_id: id === unassigned.id ? null : id });
          setPickingCourse(false);
        }}
        onClose={() => setPickingCourse(false)}
      />
    </Card>
  );
}
