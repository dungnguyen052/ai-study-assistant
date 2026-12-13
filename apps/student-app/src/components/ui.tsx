import type { ReactNode, Ref } from "react";
import { useState } from "react";
import {
  KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, StyleSheet,
  Text as NativeText, type TextProps, TextInput, type TextInputProps, View,
  type StyleProp, type ViewStyle, useWindowDimensions,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { isLoaded } from "expo-font";
import { C, R } from "../theme/tokens";
import { Icon } from "./artwork";

export { Icon, Illustration, CourseArt, courseTint, BrandMark, Avatar } from "./artwork";

// Native static font files carry their own weight. Applying an additional
// fontWeight can select a system face on Android or synthesize bold on web.
export function Text({ face, style, ref, ...props }: TextProps & {
  face?: "heading" | "body"; ref?: Ref<NativeText>;
}) {
  const { fontSize = 15, fontWeight } = StyleSheet.flatten(style) ?? {};
  const weight = fontWeight === "bold" ? 700 : fontWeight === "normal" ? 400 : Number(fontWeight ?? 600);
  const heading = face ? face === "heading" : fontSize >= 19 && weight >= 700;
  const family = heading
    ? weight >= 800 ? "Baloo2-ExtraBold" : "Baloo2-Bold"
    : weight >= 800 ? "Nunito-ExtraBold" : weight >= 700 ? "Nunito-Bold" : weight >= 500 ? "Nunito-SemiBold" : "Nunito-Regular";
  return <NativeText {...props} ref={ref} style={[
    { color: C.ink, fontSize, lineHeight: Math.ceil(fontSize * (heading ? 1.26 : 1.48)) },
    style, isLoaded(family) && { fontFamily: family, fontWeight: "normal" },
  ]} />;
}

export function Heading({ children, sub }: { children: ReactNode; sub?: string }) {
  const { width } = useWindowDimensions();
  return <View style={{ gap: 4, marginBottom: width > 900 ? 15 : 12, flexShrink: 1 }}>
    <Text accessibilityRole="header" face="heading" style={{ fontSize: width > 1200 ? 38 : width > 620 ? 33 : 28, fontWeight: "800", letterSpacing: -0.5 }}>{children}</Text>
    {!!sub && <Text style={{ fontSize: width > 620 ? 15 : 14, color: C.muted }}>{sub}</Text>}
  </View>;
}

export function Card({ children, tint = C.white, style }: { children: ReactNode; tint?: string; style?: StyleProp<ViewStyle> }) {
  const { width } = useWindowDimensions();
  return <View style={[styles.card, { backgroundColor: tint, padding: width < 621 ? 14 : width < 1200 ? 16 : 19 }, style]}>{children}</View>;
}
export function Label({ children }: { children: ReactNode }) {
  return <Text face="heading" style={{ fontSize: 22, fontWeight: "700", flexShrink: 1 }}>{children}</Text>;
}
export function Pill({ children, tint = C.softPeach }: { children: ReactNode; tint?: string }) {
  return <View style={[styles.pill, { backgroundColor: tint }]}>
    <Text style={{ color: tint === C.softMint ? C.green : tint === C.lavender ? C.deep : C.ink, fontSize: 12, fontWeight: "800" }}>{children}</Text>
  </View>;
}

type ButtonProps = {
  title: string; onPress: () => void; secondary?: boolean; disabled?: boolean;
  accessibilityLabel?: string; icon?: string; compact?: boolean;
  tone?: "danger" | "primary" | "secondary" | "quiet";
};

export function Action({ title, onPress, secondary, disabled = false, accessibilityLabel, icon, compact, tone = secondary ? "secondary" : "primary" }: ButtonProps) {
  const primary = tone === "primary";
  const color = primary ? C.white : tone === "danger" ? C.danger : tone === "quiet" ? C.indigo : C.ink;
  return <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel ?? title}
    accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={({ pressed, hovered }: { pressed: boolean; hovered?: boolean }) => [styles.action, {
      borderColor: primary ? C.deep : tone === "quiet" ? "transparent" : tone === "danger" ? "#EDC3C8" : C.border,
      backgroundColor: primary ? (pressed || hovered ? C.deep : C.indigo)
        : pressed || hovered ? (tone === "danger" ? C.softPeach : C.mist) : tone === "quiet" ? "transparent" : C.white,
      borderBottomWidth: primary && !pressed ? 3 : 1,
      borderWidth: primary ? 0 : 1,
      opacity: disabled ? 0.55 : 1,
      paddingHorizontal: tone === "quiet" ? 5 : compact ? 12 : 16,
      paddingVertical: compact ? 8 : 10,
    }]}>
    {!!icon && <Icon name={icon} size={compact ? 16 : 18} color={color} />}
    <Text style={{ color, textAlign: "center", flexShrink: 1, fontWeight: "800", fontSize: compact ? 14 : 15 }}>{title}</Text>
  </Pressable>;
}

export function IconButton({ name, label, onPress, disabled = false, color = C.muted, outlined }: {
  name: string; label: string; onPress: () => void; disabled?: boolean; color?: string; outlined?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled}
    accessibilityState={{ disabled }} onPress={onPress} style={({ pressed, hovered }: { pressed: boolean; hovered?: boolean }) => [
      styles.iconButton, outlined && styles.outline, (pressed || hovered) && { backgroundColor: C.mist }, disabled && { opacity: 0.5 },
    ]}>
    <Icon name={name} size={20} color={color} />
  </Pressable>;
}

export function Field({ label, icon, secureTextEntry, editable = true, multiline, placeholder, ...props }: TextInputProps & {
  placeholder: string; label?: string; icon?: string;
}) {
  const [visible, setVisible] = useState(false);
  const [focused, setFocused] = useState(false);
  return <View style={{ gap: 6, minWidth: 0 }}>
    {!!label && <Text style={{ fontSize: 14, fontWeight: "800" }}>{label}</Text>}
    <View style={[
      styles.input,
      { borderColor: focused ? C.indigo : "#949BB9", backgroundColor: editable ? C.white : C.canvas },
      focused && Platform.OS === "web" && { outlineWidth: 1, outlineStyle: "solid", outlineColor: C.indigo },
    ]}>
      {!!icon && <Icon name={icon} size={19} color={C.muted} />}
      <TextInput autoCapitalize="none" {...props} accessibilityLabel={props.accessibilityLabel ?? label ?? placeholder}
        onFocus={e => { setFocused(true); props.onFocus?.(e); }} onBlur={e => { setFocused(false); props.onBlur?.(e); }}
        placeholder={placeholder} placeholderTextColor={C.muted} editable={editable} multiline={multiline}
        secureTextEntry={secureTextEntry && !visible} style={[styles.value, isLoaded("Nunito-SemiBold") && { fontFamily: "Nunito-SemiBold" },
          multiline && { minHeight: 116, textAlignVertical: "top" }, props.style]} />
      {secureTextEntry && <IconButton name={visible ? "eye-off" : "eye"} label={visible ? "Ẩn mật khẩu" : "Hiện mật khẩu"}
        onPress={() => setVisible(!visible)} disabled={!editable} />}
    </View>
  </View>;
}

// The same content is centered on desktop and opens as a bottom sheet on mobile.
export function Sheet({ title, onClose, children, dismissOnBackdrop = false }: {
  title: string; onClose: () => void; children: ReactNode; dismissOnBackdrop?: boolean;
}) {
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  return <Modal visible transparent animationType="fade" onRequestClose={onClose}>
    <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined}
      style={{ flex: 1, justifyContent: width > 620 ? "center" : "flex-end", alignItems: "center", backgroundColor: "#15244960" }}>
      {dismissOnBackdrop && <Pressable accessible={false} style={StyleSheet.absoluteFill} onPress={onClose} />}
      <View accessibilityViewIsModal style={{ width: "96%", maxWidth: 550, maxHeight: "88%", padding: width < 500 ? 17 : 23,
        borderRadius: 25, backgroundColor: C.white, marginBottom: width > 620 ? 0 : Math.max(8, insets.bottom) }}>
        <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 10, marginBottom: 10 }}>
          <Label>{title}</Label>
          <IconButton name="x" label="Đóng" onPress={onClose} outlined />
        </View>
        <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ gap: 12, paddingBottom: 4 }}>{children}</ScrollView>
      </View>
    </KeyboardAvoidingView>
  </Modal>;
}

const styles = StyleSheet.create({
  card: { borderRadius: R.card, borderWidth: 1, borderColor: C.stroke, minWidth: 0, boxShadow: "0 3px 0 rgba(39,51,89,0.025)" },
  pill: { maxWidth: "100%", borderRadius: R.pill, paddingHorizontal: 11, paddingVertical: 6, alignSelf: "flex-start" },
  action: { maxWidth: "100%", minHeight: 44, flexDirection: "row", gap: 8, borderRadius: R.input, alignItems: "center", justifyContent: "center" },
  iconButton: { width: 44, height: 44, alignItems: "center", justifyContent: "center", borderRadius: R.input },
  outline: { borderWidth: 1, borderColor: C.stroke, backgroundColor: C.white },
  input: { borderWidth: 1, borderRadius: R.input, paddingLeft: 13, paddingRight: 5, flexDirection: "row", gap: 7, alignItems: "center" },
  value: { flex: 1, minWidth: 0, minHeight: 45, fontSize: 16, lineHeight: 23, color: C.ink, paddingVertical: 10, paddingRight: 7, outlineStyle: "solid", outlineWidth: 0 },
});
