import { useCallback, useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import * as DocumentPicker from "expo-document-picker";
import { Shell } from "../src/components/shell";
import { Action, Card, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { sampleDocs } from "../src/data/demo";
import { request, uploadFile, type Document } from "../src/lib/api";
import { useAuth } from "../src/lib/auth";

export default function Documents() {
  const { demo, token } = useAuth();
  const [documents, setDocuments] = useState<Document[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const refresh = useCallback(() => {
    if (token)
      request<Document[]>("/documents", token)
        .then(setDocuments)
        .catch((e) => setError(e.message));
  }, [token]);
  useEffect(() => {
    refresh();
  }, [refresh]);
  async function pick() {
    if (!token) return;
    setBusy(true);
    setError("");
    try {
      const selection = await DocumentPicker.getDocumentAsync({
        type: [
          "application/pdf",
          "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ],
        copyToCacheDirectory: true,
      });
      if (selection.canceled) return;
      await uploadFile(token, selection.assets[0]);
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const visible = demo ? sampleDocs : documents;
  return (
    <Shell>
      <Heading sub="Mang sách vở, bài giảng và tài liệu đi cùng bạn mọi nơi.">
        Thư viện nhỏ của tôi 📚
      </Heading>
      {demo ? (
        <Pill tint={C.softYellow}>Tài liệu mẫu · Đăng nhập để upload</Pill>
      ) : (
        <Action
          disabled={busy}
          title={busy ? "Đang tải lên..." : "+ Thêm PDF / DOCX / PPTX"}
          onPress={pick}
        />
      )}
      {!!error && (
        <Text style={{ color: C.danger, marginTop: 14 }}>{error}</Text>
      )}
      <Card
        tint={C.softMint}
        style={{ marginTop: 20, marginBottom: 20, gap: 7 }}
      >
        <Text style={{ fontSize: 19, fontWeight: "900", color: C.ink }}>
          Một trang hôm nay, một điều hay ngày mai 🌿
        </Text>
        <Text style={{ color: C.muted, fontSize: 13, lineHeight: 19 }}>
          Phiên bản nền tảng hỗ trợ lưu file. Trích xuất văn bản, tìm kiếm ngữ
          nghĩa và AI đọc tài liệu sẽ được thêm sau.
        </Text>
      </Card>
      {visible.map((doc) => (
        <View
          key={doc.id}
          style={{
            padding: 17,
            backgroundColor: C.white,
            borderColor: C.stroke,
            borderWidth: 1,
            borderRadius: 17,
            flexDirection: "row",
            alignItems: "center",
            gap: 14,
            marginBottom: 10,
          }}
        >
          <View
            style={{
              backgroundColor: doc.original_name.endsWith(".pdf")
                ? C.softPeach
                : C.lavender,
              borderRadius: 12,
              height: 48,
              width: 48,
              justifyContent: "center",
              alignItems: "center",
            }}
          >
            <Text style={{ fontWeight: "900", fontSize: 12, color: C.indigo }}>
              {doc.original_name.split(".").pop()?.toUpperCase()}
            </Text>
          </View>
          <View style={{ flex: 1, gap: 4 }}>
            <Text
              style={{ fontSize: 14, fontWeight: "800", color: C.ink }}
              numberOfLines={2}
            >
              {doc.original_name}
            </Text>
            <Text style={{ color: C.muted, fontSize: 12 }}>
              {(doc.size_bytes / 1024 / 1024).toFixed(2)} MB
            </Text>
          </View>
          <Text style={{ fontSize: 16, color: C.muted }}>⋯</Text>
        </View>
      ))}
      {!demo && !documents.length && (
        <Text style={{ color: C.muted, marginTop: 16 }}>
          Chưa có tài liệu nào. Hãy tải tài liệu đầu tiên của bạn.
        </Text>
      )}
    </Shell>
  );
}
