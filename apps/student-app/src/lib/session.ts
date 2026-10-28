import { Platform } from "react-native";

const TOKEN_KEY = "study-assistant-access-token";

export async function loadStoredToken(): Promise<string | null> {
  if (Platform.OS === "web") {
    return typeof sessionStorage === "undefined" ? null : sessionStorage.getItem(TOKEN_KEY);
  }
  const secureStore = await import("expo-secure-store");
  return secureStore.getItemAsync(TOKEN_KEY);
}

export async function storeToken(token: string): Promise<void> {
  if (Platform.OS === "web") {
    if (typeof sessionStorage !== "undefined") sessionStorage.setItem(TOKEN_KEY, token);
    return;
  }
  const secureStore = await import("expo-secure-store");
  await secureStore.setItemAsync(TOKEN_KEY, token);
}

export async function clearStoredToken(): Promise<void> {
  if (Platform.OS === "web") {
    if (typeof sessionStorage !== "undefined") sessionStorage.removeItem(TOKEN_KEY);
    return;
  }
  const secureStore = await import("expo-secure-store");
  await secureStore.deleteItemAsync(TOKEN_KEY);
}
