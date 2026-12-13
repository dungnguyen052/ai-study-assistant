import { useState } from "react";
import { useRouter } from "expo-router";
import {
  useWindowDimensions,
  View,
  ScrollView,
  KeyboardAvoidingView,
  Platform,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { Brand } from "../src/components/shell";
import { Action, Field, Text, Illustration } from "../src/components/ui";
import { C } from "../src/theme/tokens";
import { useAuth } from "../src/lib/auth";

export default function SignIn() {
  const { width } = useWindowDimensions();
  const wide = width > 900;
  const router = useRouter();
  const { login, register, viewDemo, message } = useAuth();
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
    <SafeAreaView style={{ flex: 1, backgroundColor: wide ? "#F8F8FE" : C.paper }}>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ flexGrow: 1, alignItems: "center", justifyContent: "center",
            padding: wide ? 22 : 14, paddingTop: wide ? 28 : 8 }}>
          <View style={{ width: "100%", maxWidth: wide ? 1020 : 480, flexDirection: wide ? "row" : "column",
            borderRadius: wide ? 34 : 0, overflow: "hidden", ...(wide ? { borderWidth: 1, borderColor: C.stroke, backgroundColor: C.white,
              boxShadow: "0 14px 55px rgba(52,54,113,0.07)" } : {}) }}>
            {wide ? (
              <View style={{ flex: 1, paddingVertical: 38, gap: 16, backgroundColor: C.lavender, alignItems: "center", justifyContent: "center" }}>
                <Brand />
                <Illustration name="hello" width={350} height={280} />
                <View style={{ gap: 8, paddingHorizontal: 32 }}>
                  <Text style={{ fontSize: 39, fontWeight: "800", textAlign: "center", lineHeight: 45 }}>
                    Học một chút,{"\n"}giỏi hơn mỗi ngày.
                  </Text>
                  <Text style={{ fontSize: 16, textAlign: "center", color: C.muted }}>
                    Từ trang tài liệu đầu tiên đến câu hỏi cuối cùng, luôn có một người bạn học bên cạnh.
                  </Text>
                </View>
              </View>
            ) : (
              <View style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingBottom: 12 }}>
                <Brand small />
                <Illustration name="hello" width={132} height={106} />
              </View>
            )}
            <View style={{ ...(wide ? { flex: 1 } : { borderRadius: 23, borderWidth: 1, borderColor: C.stroke }),
              justifyContent: "center", backgroundColor: C.white }}>
              <View style={{ gap: wide ? 19 : 14, padding: wide ? 42 : 18 }}>
                <View style={{ gap: 3 }}>
                  <Text accessibilityRole="header" style={{ fontSize: wide ? 37 : 29, fontWeight: "800" }}>
                    {creating ? "Làm quen nhé!" : "Mừng bạn trở lại!"}
                  </Text>
                  <Text style={{ color: C.muted }}>{creating ? "Tạo một góc học tập của riêng bạn." : "Đăng nhập để tiếp tục buổi học."}</Text>
                </View>
                {creating && <Field label="Họ và tên" placeholder="Họ và tên" autoComplete="name" value={name} onChangeText={setName} />}
                <Field label="Email" placeholder="Email" autoComplete="email" keyboardType="email-address" value={email} onChangeText={setEmail} />
                <Field label="Mật khẩu" placeholder="Mật khẩu (ít nhất 8 ký tự)" autoComplete={creating ? "new-password" : "current-password"}
                  value={password} onChangeText={setPassword} secureTextEntry />
                {!!(error || message) && <Text accessibilityRole="alert" style={{ color: C.danger }}>{error || message}</Text>}
                <Action title={loading ? "Đang kết nối..." : creating ? "Tạo tài khoản" : "Đăng nhập"}
                  icon="arrow-right" disabled={loading} onPress={submit} />
                <Action title={creating ? "Đã có tài khoản? Đăng nhập" : "Chưa có tài khoản? Đăng ký"}
                  tone="quiet" onPress={() => setCreating(v => !v)} />
                <View style={{ borderTopWidth: 1, borderColor: C.stroke, paddingTop: 9 }}>
                  <Action title="Xem bản mẫu" icon="arrow-up-right" accessibilityLabel="Xem giao diện mẫu không cần đăng nhập"
                    tone="quiet" disabled={loading} onPress={() => { viewDemo(); router.replace("/"); }} />
                  <Text style={{ color: C.muted, textAlign: "center", fontSize: 13 }}>Khám phá ứng dụng mà không cần đăng nhập.</Text>
                </View>
              </View>
            </View>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
