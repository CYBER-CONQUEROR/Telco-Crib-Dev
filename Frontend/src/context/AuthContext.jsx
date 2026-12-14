import { useEffect, useState } from "react";
import { AuthContext } from "../hooks/useAuth";
import { authService } from "../services/authService";

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [initializing, setInitializing] = useState(true);
  const [sessionError, setSessionError] = useState("");

  const [sessionCheck, setSessionCheck] = useState(0);

  function restoreSession() {
    setInitializing(true);
    setSessionError("");
    setSessionCheck((check) => check + 1);
  }

  useEffect(() => {
    let active = true;
    authService.me().then(
      (restoredUser) => {
        if (!active) return;
        setUser(restoredUser);
        setInitializing(false);
      },
      (error) => {
        if (!active) return;
        setUser(null);
        setSessionError(error.message);
        setInitializing(false);
      },
    );
    return () => {
      active = false;
    };
  }, [sessionCheck]);

  useEffect(() => {
    const expiresAt = authService.expiresAt();
    if (!user || !expiresAt) return;
    const timer = window.setTimeout(
      async () => {
        await authService.logout();
        setUser(null);
      },
      Math.max(0, expiresAt - Date.now()),
    );
    return () => window.clearTimeout(timer);
  }, [user]);

  async function login(credentials) {
    setSessionError("");
    setUser(await authService.login(credentials));
  }

  async function logout() {
    await authService.logout();
    setUser(null);
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        initializing,
        sessionError,
        restoreSession,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}
