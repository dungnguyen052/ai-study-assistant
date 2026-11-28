import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { ActivityIndicator, Text, View } from "react-native";
import { AuthProvider, useAuth } from "../src/lib/auth";
import { Action } from "../src/components/ui";
import { C } from "../src/theme/tokens";

function SessionRoutes() {
  const { status, token, message, restore } = useAuth();
  if (status === "restoring" || status === "unavailable") {
    return <View style={{ flex: 1, justifyContent: "center", alignItems: "center", padding: 24, gap: 14, backgroundColor: C.paper }}>
      {status === "restoring" && <ActivityIndicator color={C.indigo} />}
      <Text accessibilityLiveRegion="polite" style={{ color: C.ink }}>
        {status === "restoring" ? "Đang kiểm tra phiên đăng nhập…" : message}
      </Text>
      {status === "unavailable" && <Action title="Thử lại" onPress={() => void restore()} />}
    </View>;
  }
  return <Stack key={token ?? status} screenOptions={{ headerShown: false }}>
    <Stack.Protected guard={status === "authenticated" || status === "demo"}>
      {["index", "courses", "course/[id]", "documents", "notes", "practice", "progress", "profile", "tutor"].map(name =>
        <Stack.Screen name={name} key={name} />)}
    </Stack.Protected>
    <Stack.Protected guard={status !== "authenticated"}><Stack.Screen name="sign-in" /></Stack.Protected>
  </Stack>;
}

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <AuthProvider>
        <StatusBar style="dark" />
        <SessionRoutes />
      </AuthProvider>
    </SafeAreaProvider>
  );
}
