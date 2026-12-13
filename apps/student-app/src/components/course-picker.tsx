import { useState, type ReactNode } from "react";
import { ActivityIndicator, Pressable, View, useWindowDimensions } from "react-native";
import { C } from "../theme/tokens";
import { Action, Field, Icon, IconButton, Sheet, Text } from "./ui";

type Option = { id: string; title: string };
type PickerProps = {
  courses: Option[];
  options: Option[];
  loading: boolean;
  error: string;
  onRetry: () => void;
  onSelect: (id: string) => void;
  selectedId?: string;
};

// A sheet that already owns the screen can swap in these choices without stacking native modals.
export function CourseChoices({ courses, options, loading, error, onRetry, onSelect, selectedId }: PickerProps) {
  return (
    <View style={{ gap: 8 }}>
      {loading && <View style={{ gap: 8 }}>
        <ActivityIndicator color={C.indigo} />
        <Text style={{ color: C.muted }}>Đang tải môn học...</Text>
      </View>}
      {!!error && <>
        <Text accessibilityRole="alert" style={{ color: C.danger }}>{error}</Text>
        <Action title="Thử tải lại môn học" onPress={onRetry} secondary disabled={loading} />
      </>}
      {[...options, ...(!loading && !error ? courses : [])].map((item) => {
        const selected = item.id === selectedId;
        return (
          <Pressable key={item.id} accessibilityRole="button" accessibilityState={{ selected }}
            onPress={() => onSelect(item.id)}
            style={({ pressed }) => ({
              flexDirection: "row", alignItems: "center", gap: 12, minHeight: 50, padding: 13,
              borderRadius: 14, borderWidth: 1, borderColor: selected ? C.indigo : C.stroke,
              backgroundColor: pressed || selected ? C.mist : C.white,
            })}>
            <Icon name={options.includes(item) ? "folder-open" : "book-open"} color={C.indigo} size={19} />
            <Text style={{ flex: 1, color: C.ink, fontSize: 15, fontWeight: "700" }}>{item.title}</Text>
            {selected && <Icon name="check" size={19} color={C.indigo} />}
          </Pressable>
        );
      })}
      {!loading && !error && courses.length === 0 && <Text style={{ color: C.muted }}>Chưa có môn học nào.</Text>}
    </View>
  );
}

export function CoursePicker({ visible, title, onClose, ...choices }: PickerProps & {
  visible: boolean;
  title: string;
  onClose: () => void;
}) {
  if (!visible) return null;
  return (
    <Sheet title={title} onClose={onClose} dismissOnBackdrop>
      <CourseChoices {...choices} />
      <Action title="Đóng danh sách môn học" onPress={onClose} secondary />
    </Sheet>
  );
}

export function LibraryHeader({ title, sub, action, embedded, search }: {
  title: string;
  sub: string;
  action?: { title: string; icon: string; label: string; onPress: () => void; disabled: boolean };
  embedded?: boolean;
  search?: { visible: boolean; toggle: () => void };
}) {
  const { width } = useWindowDimensions();
  const compact = width < 640;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
      <View style={{ flex: 1, gap: 3 }}>
        <Text accessibilityRole="header" face="heading" style={{
          color: C.ink, fontWeight: "900", fontSize: embedded ? (compact ? 21 : 24) : compact ? 28 : 36,
        }}>{title}</Text>
        {!embedded && <Text style={{ color: C.muted, fontSize: compact ? 13 : 15, lineHeight: compact ? 19 : 22 }}>{sub}</Text>}
      </View>
      {embedded && search && <IconButton name={search.visible ? "x" : "search"}
        label={(search.visible ? "Đóng tìm kiếm " : "Tìm ") + title.toLowerCase()} onPress={search.toggle} />}
      {action && (embedded
        ? <IconButton name="plus" label={action.label} onPress={action.onPress} disabled={action.disabled} outlined />
        : <Action title={action.title} icon={action.icon} accessibilityLabel={action.label}
            onPress={action.onPress} disabled={action.disabled} compact={compact} />)}
    </View>
  );
}

export function LibrarySearch({ placeholder, value, onChangeText, filter }: {
  placeholder: string;
  value: string;
  onChangeText: (value: string) => void;
  filter?: { title: string; onPress: () => void; disabled: boolean };
}) {
  const { width } = useWindowDimensions();
  const compact = width < 640;
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: compact ? 8 : 12 }}>
      <View style={{ flex: 1, maxWidth: 390 }}>
        <Field icon="search" placeholder={placeholder} value={value} onChangeText={onChangeText} />
      </View>
      {filter && <Pressable accessibilityRole="button" accessibilityLabel={"Bộ lọc: " + filter.title}
        onPress={filter.onPress} disabled={filter.disabled}
        style={({ pressed }) => ({
          flexDirection: "row", gap: 7, alignItems: "center", minHeight: 46, maxWidth: "42%",
          borderRadius: 14, borderWidth: 1, borderColor: C.border, paddingHorizontal: compact ? 11 : 16,
          backgroundColor: pressed ? C.mist : C.white, opacity: filter.disabled ? 0.5 : 1,
        })}>
        <Icon name="list-filter" color={C.indigo} size={18} />
        <Text numberOfLines={1} style={{ flexShrink: 1, color: C.ink, fontSize: 14, fontWeight: "700" }}>{filter.title}</Text>
      </Pressable>}
    </View>
  );
}

export function LibraryBack({ title, onPress, disabled, label }: {
  title: string;
  onPress: () => void;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label ?? title} disabled={disabled} onPress={onPress}
      style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 5, minHeight: 44, opacity: pressed || disabled ? 0.6 : 1 })}>
      <Icon name="chevron-left" color={C.indigo} size={18} />
      <Text style={{ color: C.indigo, fontWeight: "800", fontSize: 15 }}>{title}</Text>
    </Pressable>
  );
}

// Use the actual content width so sidebars and split-screen tablets don't squeeze the cards.
export function LibraryGrid({ count, children }: {
  count: number;
  children: (itemWidth: number | "100%", compact: boolean) => ReactNode;
}) {
  const [width, setWidth] = useState(0);
  const compact = width < 575;
  const columns = compact || count <= 1 ? 1 : width >= 880 && count >= 3 && count !== 4 ? 3 : 2;
  const gap = columns === 3 ? 20 : 14;
  const itemWidth = columns === 1 ? "100%" : Math.floor((width - gap * (columns - 1)) / columns);
  return (
    <View onLayout={(event) => setWidth(event.nativeEvent.layout.width)}
      style={{ flexDirection: "row", flexWrap: "wrap", gap }}>
      {children(itemWidth, compact)}
    </View>
  );
}
