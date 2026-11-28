import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback } from "react";
import { Pressable, Text } from "react-native";
import { Shell } from "../src/components/shell";
import { Heading } from "../src/components/ui";
import { NotePanel } from "../src/components/note-panel";
import { C } from "../src/theme/tokens";

export default function Notes() {
  const { course_id, open_id } = useLocalSearchParams<{ course_id?: string | string[]; open_id?: string | string[] }>();
  const courseId = Array.isArray(course_id) ? course_id[0] : course_id;
  const openId = Array.isArray(open_id) ? open_id[0] : open_id;
  const router = useRouter();
  const clearOpenId = useCallback(() => router.setParams({ open_id: undefined }), [router]);
  return (
    <Shell>
      {courseId && (
        <Pressable accessibilityRole="button" onPress={() => router.navigate({ pathname: "/course/[id]", params: { id: courseId } })} style={{ marginBottom: 18 }}>
          <Text style={{ color: C.indigo, fontWeight: "800" }}>← Quay lại môn học</Text>
        </Pressable>
      )}
      <Heading sub="Những suy nghĩ nhỏ hôm nay có thể thành ý tưởng lớn mai sau.">
        {courseId ? "Ghi chú môn học ✎" : "Ghi chú của tôi ✎"}
      </Heading>
      <NotePanel key={courseId ?? "all"} courseId={courseId} openId={openId} onOpenHandled={clearOpenId} />
    </Shell>
  );
}
