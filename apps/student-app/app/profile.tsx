import { Text, View } from "react-native";
import { useRouter } from "expo-router";
import { Shell } from "../src/components/shell";
import { Action, Card, Heading, Pill } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";
import { baseUrl } from "../src/lib/api";

export default function Profile() {
  const { demo, user, logout } = useAuth();
  const router = useRouter();
  return (
    <Shell>
      <Heading sub="Không gian của bạn, theo cách bạn thích.">
        Hồ sơ & cài đặt ♡
      </Heading>
      <Card tint={C.softPeach} style={{ gap: 8, marginBottom: 17 }}>
        <Text style={{ fontSize: 37 }}>🌼</Text>
        <Text style={{ fontSize: 22, fontWeight: "900", color: C.ink }}>
          {user?.full_name ?? "Sinh viên nhỏ chăm chỉ"}
        </Text>
        <Text style={{ color: C.muted }}>
          {user?.email ?? "Chưa đăng nhập · xem bản thiết kế mẫu"}
        </Text>
      </Card>
      <Card style={{ gap: 18, marginBottom: 18 }}>
        {[
          "Mục tiêu học tập",
          "Thông báo",
          "Giao diện  ·  Sáng",
          "Ngôn ngữ  ·  Tiếng Việt",
          "Quyền riêng tư",
        ].map((label) => (
          <Text
            key={label}
            style={{
              color: C.ink,
              fontSize: 15,
              paddingVertical: 8,
              borderBottomWidth: 1,
              borderColor: C.stroke,
            }}
          >
            {label} ›
          </Text>
        ))}
        <Text style={{ fontSize: 11, color: C.muted }}>
          Các mục trên đang là khung giao diện và chưa chỉnh sửa được.
        </Text>
      </Card>
      <Pill tint={C.lavender}>API dự kiến: {baseUrl}</Pill>
      <View style={{ height: 14 }} />
      <Action
        title={demo ? "Đăng nhập / tạo tài khoản" : "Đăng xuất"}
        onPress={() => {
          if (demo) router.push("/sign-in");
          else void logout();
        }}
      />
    </Shell>
  );
}
