import { Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Card, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";

export default function Tutor() {
  return (
    <Shell>
      <Heading sub="Sau khi hoàn thiện nền tảng, AI Tutor sẽ được đưa vào đúng không gian này.">
        Trợ lý học tập ✧
      </Heading>
      <Card
        tint={C.lavender}
        style={{
          gap: 16,
          minHeight: 260,
          justifyContent: "center",
          alignItems: "center",
        }}
      >
        <Text style={{ fontSize: 48 }}>✦</Text>
        <Text
          style={{
            fontSize: 25,
            color: C.ink,
            fontWeight: "900",
            textAlign: "center",
          }}
        >
          Một người bạn học thông minh,\nsẽ sớm xuất hiện.
        </Text>
        <Pill tint={C.white}>Dành cho giai đoạn tích hợp AI</Pill>
        <Text style={{ color: C.muted, textAlign: "center", lineHeight: 21 }}>
          Hiện chưa có LLM, RAG hay model Fine-tune. Chúng ta sẽ tích hợp sau
          khi Authentication, Courses, Documents và Notes đã ổn định.
        </Text>
      </Card>
    </Shell>
  );
}
