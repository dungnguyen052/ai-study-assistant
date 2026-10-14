import { useCallback, useEffect, useState } from "react";
import { Pressable, Text, View, useWindowDimensions } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { sampleNotes } from "../src/data/demo";
import { request, type Note } from "../src/lib/api";
import { useAuth } from "../src/lib/auth";

export default function Notes() {
  const { demo, token } = useAuth();
  const [notes, setNotes] = useState<Note[]>([]);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState("");
  const { width } = useWindowDimensions();
  const refresh = useCallback(() => {
    if (token)
      request<Note[]>("/notes", token)
        .then(setNotes)
        .catch((e) => setError(e.message));
  }, [token]);
  useEffect(() => {
    refresh();
  }, [refresh]);
  async function save() {
    if (!token || !title.trim()) return;
    try {
      await request("/notes", token, {
        method: "POST",
        body: JSON.stringify({ title: title.trim(), content }),
      });
      setTitle("");
      setContent("");
      setEditing(false);
      setError("");
      refresh();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  const visible = demo
    ? sampleNotes
    : notes.map((n, i) => ({
        ...n,
        color: [C.softPeach, C.softMint, C.softYellow, C.lavender][i % 4],
      }));
  return (
    <Shell>
      <Heading sub="Những suy nghĩ nhỏ hôm nay có thể thành ý tưởng lớn mai sau.">
        Ghi chú của tôi ✎
      </Heading>
      {demo ? (
        <Pill tint={C.softYellow}>Đang xem các ghi chú mẫu</Pill>
      ) : (
        <Action
          title={editing ? "Đóng trình tạo ghi chú" : "+ Viết ghi chú mới"}
          onPress={() => setEditing((v) => !v)}
        />
      )}
      {!demo && editing && (
        <Card style={{ gap: 12, marginTop: 17 }}>
          <Field
            placeholder="Tiêu đề ghi chú"
            value={title}
            onChangeText={setTitle}
          />
          <Field
            placeholder="Viết điều bạn muốn nhớ..."
            value={content}
            onChangeText={setContent}
            multiline
          />
          <Action title="Lưu ghi chú" onPress={save} />
        </Card>
      )}
      {!!error && (
        <Text style={{ color: C.danger, marginTop: 12 }}>{error}</Text>
      )}
      <View
        style={{
          flexDirection: "row",
          flexWrap: "wrap",
          gap: 14,
          marginTop: 20,
        }}
      >
        {visible.map((note) => (
          <View
            key={note.id}
            style={{
              backgroundColor: note.color,
              padding: 20,
              borderRadius: 21,
              width: width > 1000 ? "30%" : width > 650 ? "47%" : "100%",
              flexGrow: 1,
              minHeight: 155,
              justifyContent: "space-between",
            }}
          >
            <Text style={{ color: C.ink, fontSize: 19, fontWeight: "900" }}>
              {note.title}
            </Text>
            <Text
              style={{
                color: C.ink,
                lineHeight: 22,
                fontSize: 13,
                marginTop: 10,
              }}
            >
              {note.content}
            </Text>
            <Text style={{ color: C.muted, marginTop: 17, fontSize: 12 }}>
              ✦ Góc ghi nhớ
            </Text>
          </View>
        ))}
      </View>
      {!demo && !notes.length && (
        <Text style={{ color: C.muted, marginTop: 18 }}>
          Bạn chưa có ghi chú. Hãy ghi lại điều đầu tiên!
        </Text>
      )}
    </Shell>
  );
}
