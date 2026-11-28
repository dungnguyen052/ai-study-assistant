import { ActivityIndicator, Modal, ScrollView, Text, View, useWindowDimensions } from "react-native";
import { C } from "../theme/tokens";
import { Action, Card, Label } from "./ui";

type Option = { id: string; title: string };

export function CoursePicker({ visible, title, courses, options, loading, error, onRetry, onSelect, onClose }: {
  visible: boolean;
  title: string;
  courses: Option[];
  options: Option[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelect: (id: string) => void;
  onClose: () => void;
}) {
  const { height } = useWindowDimensions();
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose}>
      <View style={{ flex: 1, backgroundColor: "rgba(38,48,73,0.4)", justifyContent: "center", alignItems: "center", padding: 20 }}>
        <Card style={{ width: "100%", maxWidth: 480, gap: 12 }}>
          <Label>{title}</Label>
          {loading && <View style={{ gap: 8 }}><ActivityIndicator color={C.indigo} /><Text style={{ color: C.muted }}>Đang tải môn học...</Text></View>}
          {!!error && <><Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text><Action title="Thử tải lại môn học" onPress={onRetry} secondary disabled={loading} /></>}
          <ScrollView style={{ maxHeight: height * 0.45 }} contentContainerStyle={{ gap: 10 }}>
            {options.map((option) => <Action key={option.id} title={option.title} onPress={() => onSelect(option.id)} secondary />)}
            {!loading && !error && courses.map((course) => <Action key={course.id} title={course.title} onPress={() => onSelect(course.id)} secondary />)}
            {!loading && !error && courses.length === 0 && <Text style={{ color: C.muted }}>Chưa có môn học nào.</Text>}
          </ScrollView>
          <Action title="Đóng danh sách môn học" onPress={onClose} secondary />
        </Card>
      </View>
    </Modal>
  );
}
