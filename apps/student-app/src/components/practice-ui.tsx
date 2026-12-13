import type { ReactNode } from "react";
import { Pressable, StyleSheet, View, useWindowDimensions } from "react-native";
import Svg, { Circle } from "react-native-svg";
import { C } from "../theme/tokens";
import { Card, Icon, Illustration, Pill, Text } from "./ui";

export const practiceStyles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", gap: 10 },
  actions: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 10 },
  between: { flexDirection: "row", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 10 },
  body: { color: C.ink, fontSize: 15, lineHeight: 23, fontWeight: "700" },
  muted: { color: C.muted, fontSize: 14, lineHeight: 22 },
  small: { color: C.muted, fontSize: 13, lineHeight: 20, fontWeight: "600" },
  panel: { padding: 15, borderRadius: 16, gap: 8 },
  inset: { borderColor: C.stroke, borderWidth: 1, borderRadius: 18, padding: 16, gap: 14 },
  centered: { width: "100%", maxWidth: 860, alignSelf: "center", gap: 16 },
  progress: { height: 8, borderRadius: 8, backgroundColor: C.mist, overflow: "hidden" },
});

const s = practiceStyles;
const scoreFormat = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });

export function PracticeColumns({ children, aside }: { children: ReactNode; aside: ReactNode }) {
  const { width, fontScale } = useWindowDimensions();
  const wide = width >= 1100 && fontScale < 1.35;
  return (
    <View style={{ flexDirection: wide ? "row" : "column", gap: wide ? 24 : 16 }}>
      <View style={[{ minWidth: 0, gap: 16 }, wide && { flex: 1.82 }]}>{children}</View>
      <View style={[{ minWidth: 0, gap: 16 }, wide && { flex: 1 }]}>{aside}</View>
    </View>
  );
}

export function StudyBanner({ title, description, resting = false, children }: {
  title: string; description: string; resting?: boolean; children?: ReactNode;
}) {
  const { width, fontScale } = useWindowDimensions();
  const artWidth = width < 370 || fontScale > 1.25 ? 96 : width < 1320 ? 134 : 157;
  return (
    <View style={{ backgroundColor: C.lavender, minHeight: 145, padding: width < 600 ? 18 : 22, borderRadius: 21, justifyContent: "center" }}>
      <View pointerEvents="none" style={{ position: "absolute", right: 6, bottom: 8 }}>
        <Illustration name={resting ? "hello" : "study"} width={artWidth} height={Math.round(artWidth * 0.74)} />
      </View>
      <View style={{ gap: 7, alignItems: "flex-start", paddingRight: artWidth - 12 }}>
        <Text face="heading" style={{ fontSize: width < 600 ? 20 : 23, fontWeight: "800", color: C.indigo }}>{title}</Text>
        <Text style={{ ...s.small, color: C.ink }}>{description}</Text>
        {children}
      </View>
    </View>
  );
}

export function ScoreRing({ value, size = 104 }: { value: number; size?: number }) {
  const length = Math.PI * 88;
  const fraction = Math.max(0, Math.min(100, value)) / 100;
  return (
    <View style={{ width: size, height: size, alignItems: "center", justifyContent: "center" }}>
      <Svg width={size} height={size} viewBox="0 0 100 100" style={{ position: "absolute" }}>
        <Circle cx={50} cy={50} r={44} fill={C.white} stroke={C.lavender} strokeWidth={11} />
        <Circle cx={50} cy={50} r={44} fill="none" stroke={C.indigo} strokeWidth={11}
          strokeDasharray={[length, length]} strokeDashoffset={length * (1 - fraction)} transform="rotate(-90 50 50)" />
      </Svg>
      <Text face="heading" numberOfLines={1} adjustsFontSizeToFit style={{ maxWidth: size * 0.76, fontWeight: "800", fontSize: size > 90 ? 18 : 16, color: C.ink }}>
        {scoreFormat.format(value)}%
      </Text>
    </View>
  );
}

export function ResultSummary({ kind, title, correct, total, score, children }: {
  kind: string; title: string; correct: number; total: number; score: number; children: ReactNode;
}) {
  const { width } = useWindowDimensions();
  return (
    <Card tint={C.softMint} style={{ gap: 14, borderColor: C.mint }}>
      <View style={s.row}>
        <View style={{ flex: 1, gap: 6 }}>
          <Pill tint={C.white}>{kind}</Pill>
          <Text accessibilityRole="header" face="heading" style={{ fontWeight: "800", fontSize: width < 620 ? 26 : 34, color: C.ink }}>
            Đúng {correct}/{total} câu
          </Text>
          <Text style={s.muted}>{title}</Text>
        </View>
        <ScoreRing value={score} size={width < 370 ? 80 : 104} />
      </View>
      {children}
    </Card>
  );
}

export function Choice({ text, index, selected, correct, disabled, onPress, role = "radio" }: {
  text: string; index: number; selected: boolean; correct?: boolean; disabled: boolean;
  onPress: () => void; role?: "radio" | "button";
}) {
  const letter = String.fromCharCode(65 + index);
  const markedWrong = selected && correct === false;
  const accent = correct ? C.green : markedWrong ? C.danger : selected ? C.indigo : C.border;
  const suffix = correct ? selected ? "Bạn chọn (Đúng)" : "Đáp án đúng" : markedWrong ? "Bạn chọn" : "";
  return (
    <Pressable accessibilityRole={role} accessibilityLabel={`${letter}. ${text}${suffix ? ", " + suffix : ""}`}
      accessibilityState={role === "radio" ? { checked: selected, disabled } : { selected, disabled }}
      aria-checked={role === "radio" ? selected : undefined} disabled={disabled} onPress={onPress}
      style={({ pressed }) => ({
        flexDirection: "row", flexBasis: 275, flexGrow: 1, flexShrink: 1, alignItems: "center", minHeight: 58, gap: 12,
        borderRadius: 15, paddingHorizontal: 14, paddingVertical: 10, borderWidth: selected ? 2 : 1, borderColor: accent,
        backgroundColor: correct ? C.softMint : markedWrong ? C.softPeach : selected || pressed ? C.softLavender : C.white,
      })}>
      <View style={{ backgroundColor: selected ? accent : C.mist, borderRadius: 10, minWidth: 34, minHeight: 34, alignItems: "center", justifyContent: "center" }}>
        <Text style={{ ...s.body, color: selected ? C.white : C.ink }}>{letter}</Text>
      </View>
      <View style={{ flex: 1 }}>
        <Text style={{ ...s.body, fontWeight: "600" }}>{text}</Text>
        {!!suffix && <Text style={{ ...s.small, color: accent }}>{suffix}</Text>}
      </View>
      {(selected || correct) && <Icon name={markedWrong ? "x" : "check"} color={accent} size={18} />}
    </Pressable>
  );
}

export function ReviewStatus({ correct, blank, ai }: { correct: boolean; blank: boolean; ai?: boolean }) {
  const label = blank ? (ai ? "Chưa chọn" : "Bỏ trống") : correct ? "Đúng" : "Sai";
  const color = blank ? C.ink : correct ? C.green : C.danger;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 5, backgroundColor: blank ? C.softYellow : correct ? C.softMint : C.softPeach, borderRadius: 20, paddingHorizontal: 11, paddingVertical: 5 }}>
      {!blank && !ai && <Icon name={correct ? "check" : "x"} size={14} color={color} />}
      <Text style={{ ...s.small, color, fontWeight: "800" }}>{ai && !blank ? (correct ? "✓ " : "✗ ") : ""}{label}</Text>
    </View>
  );
}
