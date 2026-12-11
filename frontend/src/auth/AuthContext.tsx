import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, onUnauthorized, refreshSession, setAccessToken } from "../api/client";
import type { Envelope, TokenOut } from "../api/types";
import { AuthContext, type AuthState } from "./context";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading", user: null });
  const queryClient = useQueryClient();

  useEffect(() => {
    // Restore the session from the httpOnly refresh cookie on page load.
    let cancelled = false;
    void refreshSession().then((session) => {
      if (cancelled) return;
      setState(
        session
          ? { status: "authenticated", user: session.user }
          : { status: "anonymous", user: null },
      );
    });
    const off = onUnauthorized(() => {
      setState({ status: "anonymous", user: null });
      queryClient.clear();
    });
    return () => {
      cancelled = true;
      off();
    };
  }, [queryClient]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await api.post<Envelope<TokenOut>>("/auth/login", { username, password });
    setAccessToken(res.data.access_token);
    setState({ status: "authenticated", user: res.data.user });
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout");
    } finally {
      setAccessToken(null);
      queryClient.clear();
      setState({ status: "anonymous", user: null });
    }
  }, [queryClient]);

  const value = useMemo(() => ({ state, login, logout }), [state, login, logout]);
  return <AuthContext value={value}>{children}</AuthContext>;
}
