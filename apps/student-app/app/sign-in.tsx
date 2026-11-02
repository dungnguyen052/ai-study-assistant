import { useState } from "react";
import { useRouter } from "expo-router";
import {
  Text,
  View,
  ScrollView,
  KeyboardAvoidingView,
  Platform,
} from "react-native";
import { Action, Field, Card, Heading } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";

export default function SignIn() {
  const router = useRouter();
  const { login, register, viewDemo } = useAuth();
  const [creating, setCreating] = useState(false);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    setError("");
    setLoading(true);
    try {
      if (creating) await register(name, email, password);
      else await login(email, password);
      router.replace("/");
    } catch (e) {
      setError((e as Error).message || "Không thể kết nối");
    } finally {
      setLoading(false);
    }
  }
  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: C.paper }}
      behavior={Platform.OS === "ios" ? "padding" : undefined}
    >
      <ScrollView
        contentContainerStyle={{
          flexGrow: 1,
          alignItems: "center",
          justifyContent: "center",
          padding: 24,
        }}
      >
        <View style={{ width: "100%", maxWidth: 440, gap: 18 }}>
          <View style={{ alignItems: "center", marginBottom: 15 }}>
            <Text style={{ fontSize: 43, color: C.indigo }}>✦</Text>
            <Text style={{ fontWeight: "900", fontSize: 25, color: C.ink }}>
              AI Study Assistant
            </Text>
            <Text style={{ color: C.muted, marginTop: 5 }}>
              Góc học tập thân thương của bạn ♡
            </Text>
          </View>
          <Card style={{ gap: 13, padding: 25 }}>
            <Heading
              sub={
                creating
                  ? "Tạo một không gian học tập của riêng bạn."
                  : "Hôm nay lại cùng tiến bộ nhé!"
              }
            >
              {creating ? "Bắt đầu thôi ✨" : "Chào mừng trở lại!"}
            </Heading>
            {creating && (
              <Field
                placeholder="Họ và tên"
                value={name}
                onChangeText={setName}
              />
            )}
            <Field placeholder="Email" value={email} onChangeText={setEmail} />
            <Field
              placeholder="Mật khẩu (ít nhất 8 ký tự)"
              value={password}
              onChangeText={setPassword}
              secureTextEntry
            />
            {!!error && <Text style={{ color: C.danger }}>{error}</Text>}
            <Action
              title={
                loading
                  ? "Đang kết nối..."
                  : creating
                    ? "Tạo tài khoản"
                    : "Đăng nhập"
              }
              disabled={loading}
              onPress={submit}
            />
            <Action
              title={
                creating
                  ? "Đã có tài khoản? Đăng nhập"
                  : "Chưa có tài khoản? Đăng ký"
              }
              secondary
              onPress={() => setCreating((v) => !v)}
            />
            <Action
              title="Xem giao diện mẫu không cần đăng nhập"
              secondary
              onPress={() => {
                viewDemo();
                router.replace("/");
              }}
            />
          </Card>
          <Text
            style={{
              textAlign: "center",
              fontSize: 12,
              lineHeight: 19,
              color: C.muted,
            }}
          >
            Phiên đăng nhập được lưu bằng SecureStore trên thiết bị và
            sessionStorage trên web. Web sẽ yêu cầu đăng nhập lại sau khi đóng
            phiên trình duyệt; hệ thống hiện chưa có refresh token.
          </Text>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
