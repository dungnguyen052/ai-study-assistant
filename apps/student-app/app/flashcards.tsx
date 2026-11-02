import { useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Field, Heading, Label, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";
import { courseApi } from "../src/lib/courses";
import type { Course } from "../src/lib/api";
import { flashcardApi, type Flashcard, type FlashcardDeck } from "../src/lib/learning";

export default function Flashcards() {
  const { token, demo } = useAuth();
  const [decks, setDecks] = useState<FlashcardDeck[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [active, setActive] = useState<FlashcardDeck | null>(null);
  const [title, setTitle] = useState(""); const [description, setDescription] = useState("");
  const [courseId, setCourseId] = useState<string | null>(null);
  const [front, setFront] = useState(""); const [back, setBack] = useState("");
  const [editingCard, setEditingCard] = useState<Flashcard | null>(null);
  const [revealed, setRevealed] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false); const [error, setError] = useState("");

  async function load(signal?: AbortSignal) {
    if (!token) return;
    try {
      const [deckList, courseList] = await Promise.all([flashcardApi.list(token, signal), courseApi.list(token, signal)]);
      setDecks(deckList); setCourses(courseList);
    } catch (err) { if ((err as Error).name !== "AbortError") setError((err as Error).message); }
  }
  useEffect(() => {
    const controller = new AbortController();
    setDecks([]); setCourses([]); setActive(null); setError(""); setRevealed({});
    if (!demo && token) void load(controller.signal);
    return () => controller.abort();
  }, [demo, token]);

  async function openDeck(deck: FlashcardDeck) {
    if (!token) return; setBusy(true); setError(""); setTitle(""); setDescription(""); setCourseId(null);
    try { setActive(await flashcardApi.get(deck.id, token)); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  async function saveDeck() {
    if (!token || !title.trim()) return; setBusy(true); setError("");
    try {
      if (active && title) await flashcardApi.update(active.id, { title: title.trim(), description, course_id: courseId }, token);
      else await flashcardApi.create({ title: title.trim(), description, course_id: courseId }, token);
      setTitle(""); setDescription(""); setCourseId(null); setActive(null); await load();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  async function removeDeck(deck: FlashcardDeck) {
    if (!token) return; setBusy(true);
    try { await flashcardApi.remove(deck.id, token); if (active?.id === deck.id) setActive(null); await load(); }
    catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  function editDeck(deck: FlashcardDeck) { setActive(deck); setTitle(deck.title); setDescription(deck.description); setCourseId(deck.course_id); }
  function editCard(card: Flashcard) { setEditingCard(card); setFront(card.front); setBack(card.back); }
  async function saveCard() {
    if (!token || !active || !front.trim() || !back.trim()) return; setBusy(true); setError("");
    try {
      if (editingCard) await flashcardApi.updateCard(active.id, editingCard.id, { front: front.trim(), back: back.trim() }, token);
      else await flashcardApi.addCard(active.id, { front: front.trim(), back: back.trim() }, token);
      setFront(""); setBack(""); setEditingCard(null); setActive(await flashcardApi.get(active.id, token)); await load();
    } catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  async function removeCard(card: Flashcard) {
    if (!token || !active) return; setBusy(true);
    try { await flashcardApi.removeCard(active.id, card.id, token); setActive(await flashcardApi.get(active.id, token)); await load(); }
    catch (err) { setError((err as Error).message); } finally { setBusy(false); }
  }
  async function remember(card: Flashcard, value: boolean) {
    if (!token || !active) return;
    try { await flashcardApi.setState(active.id, card.id, value, token); setActive(await flashcardApi.get(active.id, token)); await load(); }
    catch (err) { setError((err as Error).message); }
  }

  if (demo) return <Shell><Heading sub="Đăng nhập để tạo và lưu tiến độ thẻ.">Flashcard</Heading><Card><Text style={{ color: C.muted }}>Flashcard thật được lưu theo tài khoản; chế độ xem trước không tạo dữ liệu giả.</Text></Card></Shell>;
  return <Shell>
    <Heading sub="Tạo bộ thẻ thủ công và lưu trạng thái đã nhớ.">Flashcard</Heading>
    {!!error && <Text accessibilityRole="alert" style={{ color: C.danger, marginBottom: 12 }}>{error}</Text>}
    <Card style={{ gap: 10, marginBottom: 18 }}>
      <Label>{active && title ? "Sửa bộ thẻ" : "Tạo bộ thẻ"}</Label>
      <Field placeholder="Tên bộ thẻ" value={title} onChangeText={setTitle} />
      <Field placeholder="Mô tả" value={description} onChangeText={setDescription} multiline />
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 7 }}><Pressable onPress={() => setCourseId(null)}><Pill tint={!courseId ? C.yellow : C.white}>Không gắn môn</Pill></Pressable>{courses.map((course) => <Pressable key={course.id} onPress={() => setCourseId(course.id)}><Pill tint={courseId === course.id ? C.yellow : C.white}>{course.title}</Pill></Pressable>)}</View>
      <Action title={active && title ? "Lưu bộ thẻ" : "Tạo bộ thẻ"} onPress={saveDeck} disabled={busy || !title.trim()} />
      {!!active && !!title && <Action title="Hủy sửa" secondary onPress={() => { setActive(null); setTitle(""); setDescription(""); setCourseId(null); }} />}
    </Card>
    <View style={{ gap: 10, marginBottom: 18 }}><Label>Bộ thẻ của bạn</Label>
      {decks.map((deck) => <Card key={deck.id} style={{ gap: 8 }}><Text style={{ color: C.ink, fontWeight: "800" }}>{deck.title} · {deck.remembered_count}/{deck.card_count} đã nhớ</Text><View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}><Action title="Mở" secondary onPress={() => openDeck(deck)} /><Action title="Sửa" secondary onPress={() => editDeck(deck)} /><Action title="Xóa" secondary onPress={() => removeDeck(deck)} /></View></Card>)}
      {!decks.length && <Text style={{ color: C.muted }}>Chưa có bộ flashcard.</Text>}
    </View>
    {active?.cards && <>
      <Card tint={C.softMint} style={{ gap: 10, marginBottom: 18 }}><Label>{editingCard ? "Sửa thẻ" : `Thêm thẻ vào ${active.title}`}</Label><Field placeholder="Mặt trước" value={front} onChangeText={setFront} multiline /><Field placeholder="Mặt sau" value={back} onChangeText={setBack} multiline /><Action title={editingCard ? "Lưu thẻ" : "Thêm thẻ"} onPress={saveCard} disabled={busy || !front.trim() || !back.trim()} />{editingCard && <Action title="Hủy sửa" secondary onPress={() => { setEditingCard(null); setFront(""); setBack(""); }} />}</Card>
      {active.cards.map((card) => <Card key={card.id} tint={card.remembered ? C.softMint : C.white} style={{ gap: 9, marginBottom: 10 }}><Text style={{ color: C.ink, fontWeight: "800" }}>{card.front}</Text>{revealed[card.id] ? <Text style={{ color: C.muted }}>{card.back}</Text> : <Action title="Lật thẻ" secondary onPress={() => setRevealed((old) => ({ ...old, [card.id]: true }))} />}<View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}><Action title={card.remembered ? "Đã nhớ" : "Đánh dấu đã nhớ"} secondary onPress={() => remember(card, !card.remembered)} /><Action title="Sửa" secondary onPress={() => editCard(card)} /><Action title="Xóa" secondary onPress={() => removeCard(card)} /></View></Card>)}
    </>}
  </Shell>;
}
