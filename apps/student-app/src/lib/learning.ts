import { request } from "./api";
import { loadWithTimeout } from "./load";

export type LearningKind = "document" | "note";

export type LastOpened = {
  kind: LearningKind;
  content_id: string;
  title: string;
  course_id: string | null;
  course_title: string | null;
};

const endpoint = "/learning/last-opened";
const pendingWrites = new Map<string, Promise<void>>();

export function recordLearningOpen(kind: LearningKind, contentId: string, token: string) {
  // Keep rapid opens in order even if a request has to refresh the session.
  const previous = pendingWrites.get(token) ?? Promise.resolve();
  const write = previous.catch(() => {}).then(() =>
    loadWithTimeout((signal) => request<void>(endpoint, token, {
      method: "PUT",
      body: JSON.stringify({ kind, content_id: contentId }),
      signal,
    })),
  );
  pendingWrites.set(token, write);

  function clear() {
    if (pendingWrites.get(token) === write) pendingWrites.delete(token);
  }

  void write.then(clear, clear);
  return write;
}

export async function getLastOpened(token: string, signal?: AbortSignal) {
  // Returning to the Dashboard can race the write started by the previous screen.
  await pendingWrites.get(token)?.catch(() => {});
  if (signal?.aborted) return null;
  return request<LastOpened | null>(endpoint, token, { signal });
}
