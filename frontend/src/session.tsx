import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useRef, useState, type ReactNode } from "react";
import { ApiError, request, type RequestOptions } from "./api";

export interface Me {
  email: string;
  name: string;
  role: "admin" | "manager" | "employee";
  organization: { id: number; name: string };
}

interface Session {
  token: string; // lives in this variable only: a page refresh forgets it
  me: Me;
}

interface SessionContext {
  session: Session | null;
  busy: boolean;
  notice: string | null;
  login(email: string, password: string): Promise<void>;
  /** Signs in with whatever answers a token: login, registering a company, accepting an invitation. */
  authenticate(path: string, body: object): Promise<void>;
  logout(notice?: string): void;
  /** Ends the session only if this token is still the current one. */
  expire(token: string | undefined): void;
}

const Context = createContext<SessionContext | null>(null);

/** Forget everything read for the previous account. clear() also drops the answers still on their way:
 *  their queries are gone, so they are written nowhere (see session.test.tsx). */
function forgetEverything(queryClient: QueryClient) {
  queryClient.clear();
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<Session | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const attempt = useRef(0); // only the latest login or logout may set the session
  const currentToken = useRef<string | undefined>(undefined); // one for all screens, also unmounted ones

  const logout = useCallback(
    (message?: string) => {
      attempt.current += 1;
      currentToken.current = undefined;
      setSession(null);
      setBusy(false);
      setNotice(message ?? null);
      forgetEverything(queryClient);
    },
    [queryClient],
  );

  const authenticate = useCallback(
    async (path: string, body: object) => {
      const mine = ++attempt.current;
      setBusy(true);
      setNotice(null);
      currentToken.current = undefined;
      setSession(null); // the old account's screens go away first, so none of them refetches
      forgetEverything(queryClient);
      try {
        const { access_token } = await request<{ access_token: string }>(path, { method: "POST", body });
        const me = await request<Me>("/me", { token: access_token });
        if (mine !== attempt.current) return;
        currentToken.current = access_token;
        setSession({ token: access_token, me });
      } finally {
        if (mine === attempt.current) setBusy(false);
      }
    },
    [queryClient],
  );

  const login = useCallback(
    (email: string, password: string) => authenticate("/auth/login", { email, password }),
    [authenticate],
  );

  const expire = useCallback(
    (token: string | undefined) => {
      // A late 401 of an earlier account must not sign out the present one.
      if (token && token === currentToken.current) logout("Your session ended. Sign in again.");
    },
    [logout],
  );

  return <Context.Provider value={{ session, busy, notice, login, authenticate, logout, expire }}>{children}</Context.Provider>;
}

export function useSession() {
  const context = useContext(Context);
  if (!context) throw new Error("useSession needs a SessionProvider");
  return context;
}

/** Requests of the signed-in account. A 401 ends the session and leads back to the login page. */
export function useApi() {
  const { session, expire } = useSession();
  const token = session?.token;
  return useCallback(
    async <T,>(path: string, options: RequestOptions = {}): Promise<T> => {
      try {
        return await request<T>(path, { ...options, token });
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) expire(token);
        throw error;
      }
    },
    [token, expire],
  );
}

/** Every query key starts with the company and user, so one account never finds another's answer. */
export function useScopedKey() {
  const { session } = useSession();
  return (...key: unknown[]) => [session?.me.organization.id, session?.me.email, ...key];
}

interface QueryOptions<T> {
  enabled?: boolean;
  /** Polling: how long until the next request, decided from the last answer; false stops. */
  refetchInterval?: (data: T | undefined) => number | false;
}

export function useApiQuery<T>(key: readonly unknown[], path: string, options: QueryOptions<T> = {}) {
  const { session } = useSession();
  const api = useApi();
  const scoped = useScopedKey();
  const { enabled = true, refetchInterval } = options;
  return useQuery<T>({
    queryKey: scoped(...key),
    queryFn: () => api<T>(path),
    enabled: enabled && session !== null,
    refetchInterval: refetchInterval && ((query) => refetchInterval(query.state.data)),
  });
}
