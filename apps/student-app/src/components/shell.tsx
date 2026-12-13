import { useCallback, useState, type ReactNode, type Ref } from "react";
import { useFocusEffect, useRouter, type Href, usePathname } from "expo-router";
import { Platform, Pressable, ScrollView, StyleSheet, View, useWindowDimensions } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { C } from "../theme/tokens";
import { useAuth } from "../lib/auth";
import { Avatar, BrandMark, Icon, IconButton, Sheet, Text } from "./ui";
import { DestinationRow, QuickPanel } from "./quick-panel";

const links = {
  home: { label: "Trang chủ", icon: "house", path: "/" },
  courses: { label: "Môn học", icon: "book-open", path: "/courses" },
  documents: { label: "Tài liệu", icon: "folder-open", path: "/documents" },
  notes: { label: "Ghi chú", icon: "notebook-pen", path: "/notes" },
  practice: { label: "Luyện tập", icon: "list-checks", path: "/practice" },
  tutor: { label: "Gia sư AI", icon: "sparkles", path: "/tutor" },
  progress: { label: "Tiến độ", icon: "chart-no-axes-column", path: "/progress" },
  profile: { label: "Hồ sơ", icon: "user-round", path: "/profile" },
};
const study = [links.home, links.courses, links.documents, links.notes];
const review = [links.practice, links.tutor, links.progress];
const overflow = [links.documents, links.notes, links.progress, links.profile];
const bottom = [links.home, links.courses, links.tutor, links.practice, { label: "Thêm", icon: "ellipsis", path: "more" }];
type Navigate = (path: Href) => void;

export function Brand({ small = false }: { small?: boolean }) {
  return <View style={styles.row}>
    <BrandMark size={small ? 40 : 47} />
    <View style={{ flexDirection: "row", gap: 5, marginLeft: -6 }}>
      {["AI", "Study"].map((s, i) => <Text key={s} face="heading" style={{
        fontSize: small ? 22 : 26, color: i ? C.indigo : C.ink, fontWeight: "800", letterSpacing: -0.6,
      }}>{s}</Text>)}
    </View>
  </View>;
}

function Navigation({ items, navigate, more }: { items: typeof study; navigate: Navigate; more?: () => void }) {
  const path = usePathname();
  const compact = !!more;
  return <View style={compact ? styles.bottom : { gap: 5 }}>
    {items.map(item => {
      const extra = item.path === "more";
      const selected = extra ? overflow.some(i => i.path === path)
        : path === item.path || (item === links.courses && path.startsWith("/course/"));
      const color = selected ? C.indigo : C.muted;
      return <Pressable key={item.path} accessibilityRole="button" accessibilityLabel={item.label}
        accessibilityState={{ selected }} onPress={extra ? more : () => navigate(item.path as Href)}
        style={({ pressed, hovered }: { pressed: boolean; hovered?: boolean }) => [
          compact ? styles.tab : styles.nav,
          (pressed || hovered || selected) && { backgroundColor: selected ? "#EAEAFE" : C.mist },
        ]}>
        <Icon name={item.icon} size={21} color={color} />
        <Text style={{ fontSize: compact ? 12 : 15, color, flexShrink: 1, textAlign: compact ? "center" : "left", fontWeight: selected ? "800" : "700" }}>{item.label}</Text>
        {selected && !compact && <View style={styles.dot} />}
      </Pressable>;
    })}
  </View>;
}

function Sidebar({ navigate }: { navigate: Navigate }) {
  const { user, demo } = useAuth();
  const { width, height } = useWindowDimensions();
  const narrow = width < 1220;
  return <ScrollView style={{ flexGrow: 0, flexShrink: 0, width: narrow ? 201 : width >= 1430 ? 246 : 222,
    backgroundColor: "#FFFEFA", borderRightWidth: 1, borderRightColor: C.stroke }}
    contentContainerStyle={{ flexGrow: 1, paddingHorizontal: narrow ? 12 : 20, paddingVertical: height < 770 ? 13 : 19, gap: height < 770 ? 12 : 19 }}>
    <Pressable accessibilityRole="button" accessibilityLabel="AI Study" onPress={() => navigate("/")}>
      <Brand small={narrow} />
    </Pressable>
    <View style={{ gap: 10 }}>
      <Text style={styles.group}>GÓC HỌC TẬP</Text>
      <Navigation items={study} navigate={navigate} />
    </View>
    <View style={{ gap: 10 }}>
      <Text style={styles.group}>ÔN TẬP</Text>
      <Navigation items={review} navigate={navigate} />
    </View>
    <View style={{ marginTop: "auto", gap: 15 }}>
      {height > 710 && <Pressable accessibilityRole="button" accessibilityLabel="Hỏi Gia sư AI" onPress={() => navigate("/tutor")}
        style={({ pressed }) => ({ gap: 6, padding: 15, borderRadius: 18, backgroundColor: pressed ? C.yellow : C.softYellow })}>
        <View style={[styles.row, { gap: 6 }]}>
          <Icon name="sparkles" color="#91520B" size={17} />
          <Text style={{ fontSize: 14, fontWeight: "800", color: "#69451B", flexShrink: 1 }}>Hỏi Gia sư AI</Text>
        </View>
        <Text style={{ fontSize: 13, color: "#69451B" }}>Gặp bài khó? Cùng tìm lời giải nhé.</Text>
      </Pressable>}
      <Pressable accessibilityRole="button" accessibilityLabel="Hồ sơ" onPress={() => navigate("/profile")}
        style={[styles.row, { paddingTop: 14, borderTopWidth: 1, borderColor: C.stroke }]}>
        <Avatar />
        <View style={{ flex: 1 }}>
          <Text numberOfLines={1} style={{ fontWeight: "800" }}>{user?.full_name || "Khách"}</Text>
          <Text style={{ color: C.muted, fontSize: 13 }}>{demo ? "Bản xem trước" : "Hồ sơ"}</Text>
        </View>
        <Icon name="chevron-right" size={17} color={C.muted} />
      </Pressable>
    </View>
  </ScrollView>;
}

type Panel = "more" | "search" | "tasks";

function Toolbar({ wide, open, navigate }: { wide: boolean; open: (panel: Panel) => void; navigate: Navigate }) {
  const now = new Date();
  const day = now.getDay() === 0 ? "Chủ nhật" : "Thứ " + ["", "hai", "ba", "tư", "năm", "sáu", "bảy"][now.getDay()];
  return <View style={[styles.row, { justifyContent: "space-between", marginBottom: wide ? 14 : 8 }]}>
    {wide ? <View style={styles.row}>
      <Icon name="calendar-days" color={C.indigo} size={18} />
      <Text style={{ fontSize: 14, color: C.muted }}>{day}, {now.getDate()} tháng {now.getMonth() + 1}</Text>
    </View> : <Pressable accessibilityLabel="AI Study" accessibilityRole="button" onPress={() => navigate("/")}>
      <Brand small />
    </Pressable>}
    <View style={[styles.row, { gap: wide ? 10 : 0 }]}>
      {wide ? <Pressable accessibilityRole="button" accessibilityLabel="Tìm nhanh" onPress={() => open("search")} style={[styles.row, styles.search]}>
        <Icon name="search" color={C.muted} />
        <Text style={{ flex: 1, fontSize: 14, color: C.muted }}>Tìm nhanh…</Text>
        {Platform.OS === "web" && <Text style={{ color: C.indigo, backgroundColor: C.canvas, paddingHorizontal: 6, borderRadius: 6 }}>/</Text>}
      </Pressable> : <IconButton label="Tìm nhanh" name="search" onPress={() => open("search")} />}
      <IconButton name="bell" label="Nhắc việc" outlined={wide} onPress={() => open("tasks")} />
      {!wide && <Pressable accessibilityRole="button" accessibilityLabel="Hồ sơ" style={styles.account} onPress={() => navigate("/profile")}><Avatar size={37} /></Pressable>}
    </View>
  </View>;
}

export function Shell({ children, interceptNavigation, scrollRef }: {
  children: ReactNode; interceptNavigation?: (open: () => void) => void; scrollRef?: Ref<ScrollView>;
}) {
  const router = useRouter();
  const { width } = useWindowDimensions();
  const wide = width > 900;
  const [panel, setPanel] = useState<Panel | null>(null);
  const close = () => setPanel(null);

  useFocusEffect(useCallback(() => {
    if (Platform.OS !== "web" || panel) return;
    function keydown(e: KeyboardEvent) {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented) return;
      if (document.querySelector('[aria-modal="true"]') || document.activeElement?.matches('input,textarea,select,[contenteditable]')) return;
      e.preventDefault();
      setPanel("search");
    }
    document.addEventListener("keydown", keydown);
    return () => document.removeEventListener("keydown", keydown);
  }, [panel]));

  function navigate(path: Href) {
    close();
    const open = () => router.navigate(path);
    if (interceptNavigation) interceptNavigation(open);
    else open();
  }
  return <SafeAreaView style={{ flex: 1, backgroundColor: C.paper }}>
    <View style={{ flex: 1, flexDirection: "row" }}>
      {wide && <Sidebar navigate={navigate} />}
      <View style={{ flex: 1, minWidth: 0 }}>
        <ScrollView ref={scrollRef} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
          contentContainerStyle={{ width: "100%", maxWidth: 1440, alignSelf: "center",
            paddingHorizontal: wide ? (width > 1250 ? 30 : 21) : width < 391 ? 14 : 18,
            paddingTop: wide ? 18 : 7, paddingBottom: 28 }}>
          <Toolbar wide={wide} open={setPanel} navigate={navigate} />
          {children}
        </ScrollView>
        {!wide && <Navigation items={bottom} navigate={navigate} more={() => setPanel("more")} />}
      </View>
    </View>
    {panel === "more" && <Sheet title="Thêm" onClose={close} dismissOnBackdrop>
      {overflow.map(item => <DestinationRow key={item.path} item={item} navigate={navigate} />)}
    </Sheet>}
    {(panel === "tasks" || panel === "search") && <QuickPanel tasks={panel === "tasks"} navigate={navigate} close={close} />}
  </SafeAreaView>;
}

const styles = StyleSheet.create({
  row: { flexDirection: "row", alignItems: "center", gap: 11 },
  nav: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12, paddingVertical: 11, minHeight: 46, borderRadius: 14 },
  group: { fontSize: 11.5, fontWeight: "800", letterSpacing: 1.1, color: C.muted, marginLeft: 12 },
  bottom: { flexDirection: "row", justifyContent: "space-around", backgroundColor: C.white, padding: 7, borderTopWidth: 1, borderColor: C.stroke },
  tab: { flex: 1, alignItems: "center", justifyContent: "center", minHeight: 51, gap: 3, borderRadius: 13 },
  account: { width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  dot: { width: 7, height: 7, marginLeft: "auto", borderRadius: 4, backgroundColor: C.indigo },
  search: { backgroundColor: C.white, minHeight: 44, width: 243, paddingHorizontal: 14, borderColor: "#D4D8E8", borderWidth: 1, borderRadius: 16 },
});
