import { View, useWindowDimensions } from "react-native";
import { useRouter } from "expo-router";
import { Shell } from "../src/components/shell";
import { Action, Avatar, Card, Heading, Icon, Label, Pill, Text } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";
import { baseUrl } from "../src/lib/api";

const preferences = [
  ["target", "Mục tiêu học tập"], ["bell", "Thông báo"], ["palette", "Giao diện  ·  Sáng"],
  ["languages", "Ngôn ngữ  ·  Tiếng Việt"], ["shield-check", "Quyền riêng tư"],
];

export default function Profile() {
  const { demo, user, logout } = useAuth();
  const router = useRouter();
  const { width } = useWindowDimensions();
  const wide = width > 1040 || (width > 720 && width <= 900);

  return <Shell>
    <View style={{ width: "100%", maxWidth: 940, alignSelf: "center" }}>
      <Heading sub="Tài khoản và cách bạn học.">Hồ sơ</Heading>
      <View style={{ flexDirection: wide ? "row" : "column", alignItems: "stretch", gap: 18 }}>
        <View style={[{ gap: 16 }, wide && { flex: 1 }]}>
          <Card style={{ gap: 17 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 14 }}>
              <Avatar size={70} />
              <View style={{ flex: 1 }}>
                <Text style={{ fontSize: 24, fontWeight: "800" }}>{user?.full_name ?? "Khách"}</Text>
                <Text selectable style={{ color: C.muted }}>{user?.email ?? "Chưa đăng nhập"}</Text>
              </View>
            </View>
            {demo ? <View style={{ backgroundColor: C.softMint, borderRadius: 16, padding: 15 }}>
              <Text style={{ color: C.green }}>Bạn đang dùng bản xem trước với dữ liệu minh họa.</Text>
            </View> : <Action title="Xem tiến độ học tập" icon="chart-no-axes-column" onPress={() => router.navigate("/progress")} />}
            <Action title={demo ? "Đăng nhập / tạo tài khoản" : "Đăng xuất"} icon={demo ? "log-in" : "log-out"}
              secondary={!demo} onPress={() => {
                if (demo) router.push("/sign-in");
                else void logout();
              }} />
          </Card>
          <Pill tint={C.lavender}>API dự kiến: {baseUrl}</Pill>
        </View>
        <Card style={[{ gap: 12 }, wide && { flex: 1 }]}>
          <Label>Tùy chọn</Label>
          {preferences.map(([icon, label]) => <View key={icon} style={{ flexDirection: "row", alignItems: "center", gap: 14 }}>
            <View style={{ backgroundColor: C.mist, borderRadius: 13, padding: 10 }}>
              <Icon name={icon} color={C.indigo} />
            </View>
            <Text style={{ flex: 1, fontWeight: "700" }}>{label}</Text>
          </View>)}
          <Text style={{ color: C.muted, fontSize: 13 }}>Các mục trên đang là khung giao diện và chưa chỉnh sửa được.</Text>
        </Card>
      </View>
    </View>
  </Shell>;
}
