import { createContext, useContext, useEffect, useSyncExternalStore, type ReactNode } from "react";
import { onIdentityChange } from "./session-persistence";
import { login, logout, register, restore, snapshot, subscribe, viewDemo } from "./session";

const actions = { login, logout, register, restore, viewDemo };
type AuthContextValue = ReturnType<typeof snapshot> & typeof actions & { demo: boolean };
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const state = useSyncExternalStore(subscribe, snapshot, snapshot);
  useEffect(() => {
    void restore();
    return onIdentityChange(() => { void restore(); });
  }, []);
  return (
    <AuthContext.Provider value={{ ...state, ...actions, demo: state.status === "demo" }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("Missing AuthProvider");
  return context;
}
