import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import { Shell } from "../src/components/shell";
import { Action, Card, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";

const questions = [
  {
    q: "Với hàm số y = ax² + bx + c (a ≠ 0), đồ thị có dạng gì?",
    choices: ["Đường thẳng", "Đường tròn", "Parabol", "Hyperbol"],
    correct: 2,
    why: "Hàm bậc hai có đồ thị là một parabol.",
  },
  {
    q: "Trong Python, len([1, 2, 3]) có giá trị bao nhiêu?",
    choices: ["2", "3", "4", "Lỗi"],
    correct: 1,
    why: "Danh sách có 3 phần tử.",
  },
  {
    q: "Một vòng lặp for i in range(n) thông thường chạy mấy lần?",
    choices: ["n", "n + 1", "n²", "1"],
    correct: 0,
    why: "range(n) sinh n giá trị từ 0 đến n-1.",
  },
];
export default function Practice() {
  const [index, setIndex] = useState(0);
  const [selected, setSelected] = useState<number | null>(null);
  const [answers, setAnswers] = useState<(number | null)[]>([]);
  const [finished, setFinished] = useState(false);
  const correct = answers.filter((a, i) => a === questions[i].correct).length;
  function next() {
    if (selected === null) return;
    const nextAnswers = [...answers, selected];
    setAnswers(nextAnswers);
    if (index === questions.length - 1) setFinished(true);
    else {
      setIndex((i) => i + 1);
      setSelected(null);
    }
  }
  function reset() {
    setIndex(0);
    setSelected(null);
    setAnswers([]);
    setFinished(false);
  }
  return (
    <Shell>
      <Heading sub="Một câu đúng hôm nay giúp bạn tự tin hơn ngày mai.">
        Luyện tập cùng nhau ◈
      </Heading>
      <Pill tint={C.softYellow}>
        Bộ câu hỏi mẫu, chạy tại thiết bị · chưa lưu trên server
      </Pill>
      <Card style={{ maxWidth: 720, marginTop: 20, gap: 20 }}>
        {finished ? (
          <>
            <Text style={{ textAlign: "center", fontSize: 42 }}>🎉</Text>
            <Text
              style={{
                fontSize: 27,
                textAlign: "center",
                color: C.ink,
                fontWeight: "900",
              }}
            >
              Giỏi quá! Bạn đã hoàn thành.
            </Text>
            <Text
              style={{
                fontSize: 44,
                fontWeight: "900",
                color: C.indigo,
                textAlign: "center",
              }}
            >
              {correct}/{questions.length}
            </Text>
            <Text style={{ textAlign: "center", color: C.muted }}>
              Đây là kết quả tạm thời trong phiên hiện tại.
            </Text>
            <Action title="Luyện tập lại" onPress={reset} />
          </>
        ) : (
          <>
            <View
              style={{ flexDirection: "row", justifyContent: "space-between" }}
            >
              <Pill tint={C.lavender}>Thử thách nhỏ</Pill>
              <Text style={{ color: C.muted, fontWeight: "700" }}>
                Câu {index + 1}/{questions.length}
              </Text>
            </View>
            <View
              style={{ height: 7, backgroundColor: C.canvas, borderRadius: 8 }}
            >
              <View
                style={{
                  backgroundColor: C.indigo,
                  width: `${(index / questions.length) * 100}%`,
                  height: 7,
                  borderRadius: 8,
                }}
              />
            </View>
            <Text
              style={{
                color: C.ink,
                fontSize: 22,
                lineHeight: 32,
                fontWeight: "900",
              }}
            >
              {questions[index].q}
            </Text>
            {questions[index].choices.map((choice, i) => (
              <Pressable
                key={i}
                onPress={() => setSelected(i)}
                style={{
                  flexDirection: "row",
                  alignItems: "center",
                  gap: 14,
                  padding: 15,
                  borderRadius: 14,
                  borderWidth: selected === i ? 2 : 1,
                  borderColor: selected === i ? C.indigo : C.stroke,
                  backgroundColor: selected === i ? "#EEF0FF" : C.white,
                }}
              >
                <Text style={{ width: 25, color: C.indigo, fontWeight: "900" }}>
                  {"ABCD"[i]}
                </Text>
                <Text style={{ color: C.ink, fontSize: 14, flex: 1 }}>
                  {choice}
                </Text>
              </Pressable>
            ))}
            <Action
              title={
                index === questions.length - 1 ? "Nộp bài" : "Câu tiếp theo →"
              }
              onPress={next}
              disabled={selected === null}
            />
          </>
        )}
      </Card>
    </Shell>
  );
}
