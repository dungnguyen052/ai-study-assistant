export type SavedSession = {
  sessionId?: string;
  refresh?: string;
  attempt?: string;
  loggingOut?: boolean;
};

// Only coordination metadata is script-readable. The cookie is managed by the browser.
const key = "study.session.state";
export async function readSaved(): Promise<SavedSession> {
  const value = localStorage.getItem(key);
  if (!value) return {};
  try {
    const { sessionId, attempt, loggingOut } = JSON.parse(value);
    return { sessionId, attempt, loggingOut };
  } catch {
    localStorage.removeItem(key);
    return {};
  }
}

export async function writeSaved({ sessionId, attempt, loggingOut }: SavedSession) {
  if (sessionId || attempt || loggingOut) {
    localStorage.setItem(key, JSON.stringify({ sessionId, attempt, loggingOut }));
  } else {
    localStorage.removeItem(key);
  }
}

export async function withSessionLock<T>(operation: () => Promise<T>): Promise<T> {
  return navigator.locks ? await navigator.locks.request(key, operation) : await operation();
}

export function onIdentityChange(callback: () => void) {
  const listener = (event: StorageEvent) => {
    if (event.key !== key) return;
    const previous = JSON.parse(event.oldValue ?? "{}");
    const next = JSON.parse(event.newValue ?? "{}");
    if (previous.sessionId !== next.sessionId || next.loggingOut) callback();
  };
  window.addEventListener("storage", listener);
  return () => window.removeEventListener("storage", listener);
}
