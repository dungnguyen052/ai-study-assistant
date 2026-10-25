import type { ReactNode } from 'react';
import { Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { C } from '../theme/tokens';

export function Heading({ children, sub }: { children: ReactNode; sub?: string }) {
  return <View style={{ gap: 7, marginBottom: 20 }}><Text style={styles.heading}>{children}</Text>{sub && <Text style={styles.sub}>{sub}</Text>}</View>;
}
export function Card({ children, tint = C.white, style }: { children: ReactNode; tint?: string; style?: object }) {
  return <View style={[styles.card, { backgroundColor: tint }, style]}>{children}</View>;
}
export function Label({ children }: { children: ReactNode }) { return <Text style={styles.label}>{children}</Text>; }
export function Pill({ children, tint = C.softPeach }: { children: ReactNode; tint?: string }) {
  return <View style={[styles.pill, { backgroundColor: tint }]}><Text style={{ color: C.ink, fontSize: 12, fontWeight: '600' }}>{children}</Text></View>;
}
export function Action({ title, onPress, secondary = false, disabled = false }: { title: string; onPress: () => void; secondary?: boolean; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" disabled={disabled} onPress={onPress} style={[styles.action, { backgroundColor: secondary ? C.white : C.indigo, borderColor: secondary ? C.stroke : C.indigo, opacity: disabled ? 0.5 : 1 }]}><Text style={{ color: secondary ? C.ink : C.white, fontWeight: '700', fontSize: 14 }}>{title}</Text></Pressable>;
}
export function Field({ placeholder, value, onChangeText, secureTextEntry, multiline, editable = true }: { placeholder: string; value: string; onChangeText: (v: string) => void; secureTextEntry?: boolean; multiline?: boolean; editable?: boolean }) {
  return <TextInput accessibilityLabel={placeholder} placeholder={placeholder} placeholderTextColor={C.muted} value={value} onChangeText={onChangeText} secureTextEntry={secureTextEntry} multiline={multiline} editable={editable} style={[styles.input, multiline ? { minHeight: 120, textAlignVertical: 'top' } : null]} autoCapitalize="none" />;
}
const styles = StyleSheet.create({
  heading: { fontSize: 28, fontWeight: '800', color: C.ink, letterSpacing: -0.7 },
  sub: { fontSize: 14, lineHeight: 22, color: C.muted },
  card: { borderRadius: 21, borderWidth: 1, borderColor: C.stroke, padding: 19 },
  label: { fontSize: 16, fontWeight: '800', color: C.ink },
  pill: { borderRadius: 40, paddingHorizontal: 11, paddingVertical: 7, alignSelf: 'flex-start' },
  action: { paddingHorizontal: 20, paddingVertical: 14, borderRadius: 14, borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  input: { borderWidth: 1, borderColor: C.stroke, backgroundColor: C.white, borderRadius: 14, paddingHorizontal: 15, paddingVertical: 13, color: C.ink, fontSize: 14 },
});
