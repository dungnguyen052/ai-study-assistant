import { Platform } from "react-native";
import { uuid } from "expo-modules-core";
import { ApiError, configureAuthorization, request, type User } from "./api";
import { readSaved, withSessionLock, writeSaved, type SavedSession } from "./session-persistence";

type Status = "restoring" | "unavailable" | "authenticated" | "signedOut" | "demo";
type Snapshot = { status: Status; user: User | null; token: string | null; message: string };
type Issued = { access_token: string; refresh_token?: string; session_id: string; user: User };
const web = Platform.OS === "web";
const listeners = new Set<() => void>();
let state: Snapshot = { status: "restoring", user: null, token: null, message: "" };
let access = "";
let generation = 0;
let queue: Promise<unknown> = Promise.resolve();

export const snapshot = () => state;
export function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

// The UI's stable token is the session ID. Bearer credentials stay inside this module.
function publish(status: Status, issued?: Issued, message = "") {
  access = issued?.access_token ?? "";
  state = { status, token: issued?.session_id ?? null, user: issued?.user ?? null, message };
  listeners.forEach((listener) => listener());
}

function exclusive<T>(operation: () => Promise<T>) {
  const run = () => withSessionLock(operation);
  const next = queue.then(run, run);
  queue = next.catch(() => {});
  return next;
}

async function post<T>(endpoint: string, data: object, bearer?: string) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15_000);
  try {
    return await request<T>(endpoint, null, {
      method: "POST", body: JSON.stringify(data), credentials: web ? "include" : "omit",
      signal: controller.signal,
      headers: {
        "X-Study-Client": web ? "web" : "native",
        ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}),
      },
    });
  } catch (error) {
    if (controller.signal.aborted) throw new Error("Máy chủ chưa phản hồi. Vui lòng thử lại.");
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

const invalid = () => new ApiError(401, "Vui lòng đăng nhập lại.");

async function accept(result: Issued, version: number) {
  if (!web && !result.refresh_token) throw invalid();
  await writeSaved({ sessionId: result.session_id, refresh: result.refresh_token });
  if (version === generation) publish("authenticated", result);
}

async function refreshSession(saved: SavedSession, version: number, expected?: string) {
  if (!web && !saved.refresh) throw invalid();
  const attempt = saved.attempt ?? uuid.v4();
  await writeSaved({ ...saved, attempt });
  const result = await post<Issued>("/auth/refresh", { session_id: expected, attempt }, saved.refresh);
  if (expected && result.session_id !== expected) throw invalid();
  await accept(result, version);
  return result.access_token;
}

async function finishLogout(saved: SavedSession, fallbackAccess?: string) {
  await post("/auth/logout", { session_id: saved.sessionId }, saved.refresh ?? fallbackAccess);
  await writeSaved({});
  publish("signedOut");
}

export function restore() {
  const version = ++generation;
  publish("restoring");
  return exclusive(async () => {
    try {
      const saved = await readSaved();
      if (saved.loggingOut) await finishLogout(saved);
      else await refreshSession(saved, version, saved.sessionId);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        await writeSaved({});
        publish("signedOut");
      } else {
        publish("unavailable", undefined, error instanceof Error ? error.message : "Chưa thể khôi phục phiên.");
      }
    }
  });
}

export function login(email: string, password: string) {
  const version = ++generation;
  return exclusive(async () => {
    const saved = await readSaved();
    const result = await post<Issued>("/auth/login", { email, password }, saved.refresh);
    try {
      await accept(result, version);
    } catch (error) {
      await post("/auth/logout", { session_id: result.session_id }, result.refresh_token);
      throw error;
    }
  });
}

export async function register(name: string, email: string, password: string) {
  await post("/auth/register", { full_name: name, email, password });
  await login(email, password);
}

export function logout() {
  const id = state.token;
  const fallbackAccess = access;
  generation++;
  publish("restoring");
  return exclusive(async () => {
    try {
      const saved = await readSaved();
      if (id && (!saved.sessionId || saved.sessionId === id)) {
        const pending = { ...saved, sessionId: id, loggingOut: true };
        await writeSaved(pending);
        await finishLogout(pending, fallbackAccess);
      } else {
        if (id) await post("/auth/logout", { session_id: id }, fallbackAccess);
        publish("signedOut");
      }
    } catch {
      publish("unavailable", undefined, "Chưa thể hoàn tất đăng xuất. Kiểm tra kết nối rồi thử lại.");
    }
  });
}

export function viewDemo() {
  if (state.status === "signedOut") publish("demo");
}

function accessFor(id: string) {
  if (state.token !== id || !access) throw invalid();
  return access;
}

let flight: { id: string; promise: Promise<string> } | undefined;
configureAuthorization({
  access: accessFor,
  renew(id, rejected) {
    if (accessFor(id) !== rejected) return Promise.resolve(access);
    if (flight?.id === id) return flight.promise;
    const promise = exclusive(async () => {
      if (accessFor(id) !== rejected) return access;
      const saved = await readSaved();
      if (saved.sessionId !== id || saved.loggingOut) { publish("signedOut"); throw invalid(); }
      try {
        return await refreshSession(saved, generation, id);
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          await writeSaved({});
          publish("signedOut", undefined, error.message);
        }
        throw error;
      }
    }).finally(() => { if (flight?.promise === promise) flight = undefined; });
    flight = { id, promise };
    return promise;
  },
  expired(id, rejected) {
    if (state.token === id && access === rejected) void logout();
  },
});
