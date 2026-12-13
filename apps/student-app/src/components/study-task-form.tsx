import { useState } from "react";
import { Pressable, View } from "react-native";
import { C, R } from "../theme/tokens";
import { CourseChoices } from "./course-picker";
import { Action, Field, Icon, Sheet, Text } from "./ui";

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

  if (pickingCourse && !locked) {
    const closePicker = () => setPickingCourse(false);
    return (
      <Sheet title="Chọn môn học cho nhiệm vụ" onClose={closePicker}>
        <CourseChoices
          courses={courseOptions}
          options={[unassigned]}
          selectedId={draft.course_id ?? unassigned.id}
          loading={courses.status === "loading"}
          error={courses.status === "error" ? "Không thể tải danh sách môn học." : ""}
          onRetry={onRetryCourses}
          onSelect={(id) => {
            onChange({ course_id: id === unassigned.id ? null : id });
            closePicker();
          }}
        />
        <Action title="Đóng danh sách môn học" onPress={closePicker} secondary />
      </Sheet>
    );
  }

  return (
    <Sheet title={draft.id ? "Sửa nhiệm vụ" : "Thêm nhiệm vụ học tập"} onClose={onCancel}>
      <Field
        label="Tên nhiệm vụ"
        placeholder="Tên nhiệm vụ"
        value={draft.title}
        onChangeText={(title) => onChange({ title })}
        editable={!locked}
      />
      <View style={{ gap: 6 }}>
        <Text style={{ color: C.ink, fontWeight: "800", fontSize: 14 }}>Môn học</Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Môn học: ${courseName}`}
          disabled={locked}
          onPress={() => setPickingCourse(true)}
          style={({ pressed }) => ({
            flexDirection: "row", alignItems: "center", gap: 10, minHeight: 48,
            borderWidth: 1, borderColor: C.border, borderRadius: R.input,
            paddingHorizontal: 14, paddingVertical: 10, backgroundColor: pressed ? C.mist : C.white,
            opacity: locked ? 0.6 : 1,
          })}
        >
          <Text style={{ flex: 1, color: C.ink, fontSize: 16 }}>{courseName}</Text>
          <Icon name="chevron-down" color={C.ink} size={18} />
        </Pressable>
      </View>
      <Field
        label="Hạn chót (không bắt buộc)"
        placeholder="DD/MM/YYYY"
        value={draft.deadlineText}
        onChangeText={(deadlineText) => onChange({ deadlineText })}
        editable={!locked}
      />
      {!!error && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
        <Action icon="check" title={busy ? "Đang lưu…" : "Lưu nhiệm vụ"} onPress={onSave} disabled={locked} />
        <Action title="Hủy" onPress={onCancel} secondary disabled={busy} />
      </View>
    </Sheet>
  );
}
