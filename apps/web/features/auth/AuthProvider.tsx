"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { authService } from "@/services";
import {
  bootstrapSession,
  setAccessToken,
  setUnauthenticatedHandler,
} from "@/lib/api";
import type { Role, User } from "@tesseract/shared-types";

interface AuthContextValue {
  user: User | null;
  ready: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  can: (minimum: Role) => boolean;
}

const RANK: Record<Role, number> = { VIEWER: 1, ANALYST: 2, ADMIN: 3 };

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const refreshTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const scheduleRefresh = useCallback((expiresAt: string) => {
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    // Renew a minute before expiry so a long shift never gets bounced mid-task.
    const lead = new Date(expiresAt).getTime() - Date.now() - 60_000;
    refreshTimer.current = setTimeout(
      () => {
        void bootstrapSession();
      },
      Math.max(30_000, lead),
    );
  }, []);

  useEffect(() => {
    setUnauthenticatedHandler(() => {
      setUser(null);
      router.replace("/login");
    });
    return () => setUnauthenticatedHandler(null);
  }, [router]);

  // Restore the session from the HttpOnly refresh cookie on first paint.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const token = await bootstrapSession();
      if (cancelled) return;
      if (token) {
        try {
          setUser(await authService.me());
        } catch {
          setUser(null);
        }
      }
      setReady(true);
    })();
    return () => {
      cancelled = true;
      if (refreshTimer.current) clearTimeout(refreshTimer.current);
    };
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const result = await authService.login(email, password);
      setAccessToken(result.access_token);
      setUser(result.user);
      scheduleRefresh(result.expires_at);
    },
    [scheduleRefresh],
  );

  const signOut = useCallback(async () => {
    try {
      await authService.logout();
    } catch {
      /* the local session is cleared regardless */
    }
    setAccessToken(null);
    setUser(null);
    if (refreshTimer.current) clearTimeout(refreshTimer.current);
    router.replace("/login");
  }, [router]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      ready,
      signIn,
      signOut,
      can: (minimum) => (user ? RANK[user.role] >= RANK[minimum] : false),
    }),
    [user, ready, signIn, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>");
  return context;
}
