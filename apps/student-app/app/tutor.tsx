import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Label, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";
import { courseApi } from "../src/lib/courses";
import { documentApi } from "../src/lib/documents";
import type { Course, Document } from "../src/lib/api";
import { aiApi, aiErrorMessage, scopeLabel, type Conversation, type Summary } from "../src/lib/ai";

export default function Tutor() {
  const { token, demo } = useAuth();
  const [courses, setCourses] = useState<Course[]>([]);
  const [documents, setDocuments] = useState<Document[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [active, setActive] = useState<Conversation | null>(null);
  const [scopeCourse, setScopeCourse] = useState<string | null>(null);
  const [scopeDocument, setScopeDocument] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<"question" | "explain">("question");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function load() {
    if (!token) return;
    setBusy("load"); setError("");
    try {
      const [courseList, documentList, conversationList] = await Promise.all([
        courseApi.list(token), documentApi.list(token), aiApi.list(token),
      ]);
      setCourses(courseList); setDocuments(documentList); setConversations(conversationList);
    } catch (err) { setError(aiErrorMessage(err)); }
    finally { setBusy(""); }
  }

  useEffect(() => { if (!demo) void load(); }, [demo, token]);

  async function openConversation(item: Conversation) {
    if (!token) return;
    setBusy("open"); setError(""); setSummary(null);
    try { setActive(await aiApi.get(item.id, token)); }
    catch (err) { setError(aiErrorMessage(err)); }
    finally { setBusy(""); }
  }

  async function createConversation() {
    if (!token) return;
    setBusy("create"); setError(""); setSummary(null);
    try {
      const created = await aiApi.create({
        title: scopeDocument ? "Hỏi đáp tài liệu" : scopeCourse ? "Hỏi đáp môn học" : "Hỏi đáp tài liệu của tôi",
        ...(scopeDocument ? { document_id: scopeDocument } : scopeCourse ? { course_id: scopeCourse } : {}),
      }, token);
      setConversations((old) => [created, ...old]); setActive(created);
    } catch (err) { setError(aiErrorMessage(err)); }
    finally { setBusy(""); }
  }

  async function send() {
    if (!token || !active || !question.trim()) return;
    const content = question.trim();
    setBusy("send"); setError(""); setQuestion("");
    try {
      await aiApi.send(active.id, content, mode, token);
      setActive(await aiApi.get(active.id, token));
      setConversations(await aiApi.list(token));
    } catch (err) { setQuestion(content); setError(aiErrorMessage(err)); }
    finally { setBusy(""); }
  }

  async function summarize() {
    if (!token || !scopeDocument) return;
    setBusy("summary"); setError(""); setSummary(null);
    try { setSummary(await aiApi.summarize(scopeDocument, token)); }
    catch (err) { setError(aiErrorMessage(err)); }
    finally { setBusy(""); }
  }

  async function removeConversation() {
    if (!token || !active) return;
    setBusy("delete"); setError("");
    try {
      await aiApi.remove(active.id, token);
      setConversations((old) => old.filter((item) => item.id !== active.id)); setActive(null);
    } catch (err) { setError(aiErrorMessage(err)); }
    finally { setBusy(""); }
  }

  if (demo) return <Shell><Heading sub="Đăng nhập để hỏi đáp trên tài liệu riêng của bạn.">Trợ lý học tập ✧</Heading><Card tint={C.lavender}><Text style={{ color: C.ink, lineHeight: 22 }}>AI Tutor sử dụng các đoạn tài liệu đã lập chỉ mục, trả lời kèm nguồn và lưu lịch sử theo tài khoản.</Text></Card></Shell>;

  const readyDocuments = documents.filter((item) => item.processing_status === "ready");
  const selectedDocument = readyDocuments.find((item) => item.id === scopeDocument);
  const selectedDocumentCanChat = !selectedDocument || selectedDocument.indexing_status === "ready";
  return (
    <Shell>
      <Heading sub="Hỏi đáp, giải thích và tóm tắt dựa trên tài liệu của chính bạn.">Trợ lý học tập ✧</Heading>
      {!!error && <Text accessibilityRole="alert" style={{ color: C.danger, marginBottom: 12 }}>{error}</Text>}
      {busy === "load" && <ActivityIndicator color={C.indigo} />}
      <Card tint={C.softMint} style={{ gap: 12, marginBottom: 16 }}>
        <Label>Phạm vi kiến thức</Label>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          <Pressable onPress={() => { setScopeCourse(null); setScopeDocument(null); }}><Pill tint={!scopeCourse && !scopeDocument ? C.yellow : C.white}>Tất cả</Pill></Pressable>
          {courses.map((course) => <Pressable key={course.id} onPress={() => { setScopeCourse(course.id); setScopeDocument(null); }}><Pill tint={scopeCourse === course.id ? C.yellow : C.white}>{course.title}</Pill></Pressable>)}
        </View>
        <Text style={{ color: C.muted }}>Hoặc chọn một tài liệu:</Text>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {readyDocuments.map((document) => <Pressable key={document.id} onPress={() => { setScopeDocument(document.id); setScopeCourse(null); }}><Pill tint={scopeDocument === document.id ? C.yellow : C.white}>{document.original_name}{document.indexing_status === "ready" ? "" : " · chưa lập chỉ mục AI"}</Pill></Pressable>)}
        </View>
        {selectedDocument && !selectedDocumentCanChat && <Text style={{ color: C.muted }}>Bạn vẫn có thể tóm tắt tài liệu này. Hãy lập chỉ mục AI ở trang Tài liệu trước khi tạo cuộc trò chuyện.</Text>}
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          <Action title="Cuộc trò chuyện mới" onPress={createConversation} disabled={!!busy || !selectedDocumentCanChat} />
          {scopeDocument && <Action title="Tóm tắt tài liệu" onPress={summarize} secondary disabled={!!busy} />}
        </View>
      </Card>

      {summary && <Card tint={C.softYellow} style={{ gap: 10, marginBottom: 16 }}><Label>Tóm tắt</Label><Text style={{ color: C.ink, lineHeight: 22 }}>{summary.content}</Text>{summary.citations.map((item) => <Text key={item.chunk_id} style={{ color: C.muted, fontSize: 12 }}>[{item.label}] {item.document_name}{item.page_number ? ` · trang ${item.page_number}` : ""}</Text>)}</Card>}

      <View style={{ gap: 8, marginBottom: 16 }}>
        <Label>Lịch sử hội thoại</Label>
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
          {conversations.map((item) => <Pressable key={item.id} onPress={() => openConversation(item)}><Pill tint={active?.id === item.id ? C.lavender : C.white}>{item.title} · {scopeLabel(item, courses, documents)}</Pill></Pressable>)}
          {!conversations.length && <Text style={{ color: C.muted }}>Chưa có cuộc trò chuyện.</Text>}
        </View>
      </View>

      {active && <Card style={{ gap: 14 }}>
        <View style={{ flexDirection: "row", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}><Label>{active.title}</Label><Action title="Xóa lịch sử này" onPress={removeConversation} secondary disabled={!!busy} /></View>
        {active.messages.map((message) => <View key={message.id} style={{ alignSelf: message.role === "user" ? "flex-end" : "stretch", maxWidth: "92%", backgroundColor: message.role === "user" ? C.lavender : C.softMint, borderRadius: 14, padding: 12, gap: 8 }}>
          <Text style={{ color: C.ink, lineHeight: 21 }}>{message.content}</Text>
          {message.citations.map((citation) => <Text key={citation.chunk_id} style={{ color: C.muted, fontSize: 12 }}>[{citation.label}] {citation.document_name}{citation.page_number ? ` · trang ${citation.page_number}` : ` · đoạn ${citation.chunk_index + 1}`}</Text>)}
        </View>)}
        {!active.messages.length && <Text style={{ color: C.muted }}>Hãy đặt câu hỏi đầu tiên.</Text>}
        <View style={{ flexDirection: "row", gap: 8 }}><Pressable onPress={() => setMode("question")}><Pill tint={mode === "question" ? C.yellow : C.white}>Hỏi đáp</Pill></Pressable><Pressable onPress={() => setMode("explain")}><Pill tint={mode === "explain" ? C.yellow : C.white}>Giải thích dễ hiểu</Pill></Pressable></View>
        <Field placeholder="Nhập câu hỏi dựa trên tài liệu..." value={question} onChangeText={setQuestion} multiline editable={!busy} />
        <Action title={busy === "send" ? "Đang tìm trong tài liệu..." : "Gửi câu hỏi"} onPress={send} disabled={!!busy || !question.trim()} />
      </Card>}
    </Shell>
  );
}
