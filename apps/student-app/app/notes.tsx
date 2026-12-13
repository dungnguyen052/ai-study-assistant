import { useLocalSearchParams, useRouter } from "expo-router";
import { useCallback, useRef } from "react";
import { ScrollView } from "react-native";
import { Shell } from "../src/components/shell";
import { NotePanel } from "../src/components/note-panel";

export default function Notes() {
  const { course_id, open_id, compose } = useLocalSearchParams<{
    course_id?: string | string[];
    open_id?: string | string[];
    compose?: string;
  }>();
  const courseId = Array.isArray(course_id) ? course_id[0] : course_id;
  const openId = Array.isArray(open_id) ? open_id[0] : open_id;
  const router = useRouter();
  const scroll = useRef<ScrollView>(null);
  const onRead = useCallback(() => scroll.current?.scrollTo({ y: 0, animated: false }), []);
  const clearOpenId = useCallback(() => router.setParams({ open_id: undefined }), [router]);
  const clearCompose = useCallback(() => router.setParams({ compose: undefined }), [router]);
  return (
    <Shell scrollRef={scroll}>
      <NotePanel key={courseId ?? "all"} courseId={courseId} openId={openId} onOpenHandled={clearOpenId}
        onRead={onRead} compose={compose === "1"} onComposeHandled={clearCompose} />
    </Shell>
  );
}
