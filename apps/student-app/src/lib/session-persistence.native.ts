import { requireNativeModule } from "expo";
import type { SavedSession } from "./session-persistence";

const key = "study.auth.session";
// Expo Go and standalone builds expose the same SDK 57 SecureStore module.
type Options = { keychainAccessible?: number };
const store = requireNativeModule<{
  WHEN_UNLOCKED_THIS_DEVICE_ONLY?: number;
  getValueWithKeyAsync(key: string, options: Options): Promise<string | null>;
  setValueWithKeyAsync(value: string, key: string, options: Options): Promise<void>;
  deleteValueWithKeyAsync(key: string, options: Options): Promise<void>;
}>("ExpoSecureStore");
const options: Options = store.WHEN_UNLOCKED_THIS_DEVICE_ONLY === undefined
  ? {} : { keychainAccessible: store.WHEN_UNLOCKED_THIS_DEVICE_ONLY };

export async function readSaved(): Promise<SavedSession> {
  try {
    const value = await store.getValueWithKeyAsync(key, options);
    if (!value) return {};
    const saved = JSON.parse(value);
    if (saved && typeof saved.sessionId === "string" && typeof saved.refresh === "string" && saved.refresh) {
      return saved;
    }
  } catch (error) {
    const reason = error instanceof Error ? error.message : "";
    if (!(error instanceof SyntaxError) && !/decrypt|invalidated|bad.?tag|bad.?padding/i.test(reason)) {
      throw new Error("Chưa thể đọc phiên từ bộ nhớ bảo mật. Hãy mở khóa thiết bị rồi thử lại.");
    }
  }
  await store.deleteValueWithKeyAsync(key, options);
  return {};
}

export async function writeSaved(state: SavedSession) {
  if (!state.refresh) await store.deleteValueWithKeyAsync(key, options);
  else await store.setValueWithKeyAsync(JSON.stringify(state), key, options);
}

export function withSessionLock<T>(operation: () => Promise<T>) { return operation(); }
export function onIdentityChange(_callback: () => void) { return () => {}; }
