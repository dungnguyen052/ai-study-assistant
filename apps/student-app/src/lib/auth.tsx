import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { request, setUnauthorizedHandler, type User } from "./api";
import { clearStoredToken, loadStoredToken, storeToken } from "./session";

type AuthContextValue = {
  token: string | null;
  user: User | null;
  demo: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  viewDemo: () => void;
  logout: () => void;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [demo, setDemo] = useState(true);

  function clearSession() {
    setToken(null);
    setUser(null);
    setDemo(true);
    void clearStoredToken();
  }

  useEffect(() => {
    let active = true;
    setUnauthorizedHandler(() => { if (active) clearSession(); });
    loadStoredToken()
      .then(async (storedToken) => {
        if (!storedToken) return;
        const profile = await request<User>("/users/me", storedToken);
        if (!active) return;
        setToken(storedToken);
        setUser(profile);
        setDemo(false);
      })
      .catch(() => { if (active) clearSession(); });
    return () => {
      active = false;
      setUnauthorizedHandler(null);
    };
  }, []);

  async function login(email: string, password: string) {
    const result = await request<{ access_token: string }>(
      "/auth/login",
      null,
      { method: "POST", body: JSON.stringify({ email, password }) },
    );
    const profile = await request<User>("/users/me", result.access_token);
    await storeToken(result.access_token);
    setToken(result.access_token);
    setUser(profile);
    setDemo(false);
  }
  async function register(name: string, email: string, password: string) {
    await request("/auth/register", null, {
      method: "POST",
      body: JSON.stringify({ full_name: name, email, password }),
    });
    await login(email, password);
  }
  function logout() {
    clearSession();
  }
  function viewDemo() {
    logout();
  }
  return (
    <AuthContext.Provider
      value={{ token, user, demo, login, register, viewDemo, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("Missing AuthProvider");
  return context;
}
