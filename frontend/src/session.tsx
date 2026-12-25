import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, request, type RequestOptions } from "./api";

export interface Me {
  id: number;
  email: string;
  name: string;
  role: "admin" | "manager" | "employee";
  organization: { id: number; name: string };
  /** Every company this person is in, the present one included. */
  companies?: { id: number; name: string; role: "admin" | "manager" | "employee" }[];
}

/** One person in one company: what a screen shows, and what must not change under it. */
const accountOf = (me: Me | null | undefined) => (me ? `${me.id}:${me.organization.id}` : undefined);

/** The session itself is an HttpOnly cookie that this code cannot read (ADR 0019): only whose it is lives here. */
interface Session {
  me: Me;
}

interface SessionContext {
  session: Session | null;
  /** On opening the page: asking the API whose the cookie is. No login page is shown meanwhile. */
  restoring: boolean;
  busy: boolean;
  notice: string | null;
  login(email: string, password: string): Promise<void>;
  /** Signs in with whatever sets the cookie: login, accepting an invitation. */
  authenticate(path: string, body: object): Promise<void>;
  switchCompany(id: number): Promise<void>;
  logout(notice?: string): void;
  /** Ends the session only if this account is still the current one. */
  expire(account: string | undefined): void;
  /** Another tab signed this browser in as someone else: show that account instead, from an empty cache. */
  follow(account: string | undefined): void;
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
  const [restoring, setRestoring] = useState(true);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const attempt = useRef(0); // only the latest restore, login or logout may set the session
  const current = useRef<string | undefined>(undefined); // one for all screens, also unmounted ones
  // The last logout, until the API has removed the cookie. A login waits for it: if the logout's answer came after the
  // login's, it would remove the new cookie.
  const leaving = useRef<Promise<unknown>>(Promise.resolve());

  const show = useCallback((me: Me | null) => {
    current.current = accountOf(me);
    setSession(me ? { me } : null);
  }, []);

  // A refresh keeps the cookie: ask whose it is. 401 means there is none (or it has expired): the login page.
  useEffect(() => {
    const mine = ++attempt.current;
    request<Me>("/me")
      .then((me) => mine === attempt.current && show(me))
      .catch(() => undefined)
      .finally(() => mine === attempt.current && setRestoring(false));
  }, [show]);

  const logout = useCallback(
    (message?: string) => {
      attempt.current += 1;
      show(null);
      setRestoring(false);
      setBusy(false);
      setNotice(message ?? null);
      forgetEverything(queryClient);
      // Only the API can remove an HttpOnly cookie. If it does not answer, the cookie ends with its hour anyway.
      leaving.current = request("/auth/logout", { method: "POST" }).catch(() => undefined);
    },
    [queryClient, show],
  );

  const authenticate = useCallback(
    async (path: string, body: object, as?: Me) => {
      const mine = ++attempt.current;
      setBusy(true);
      setNotice(null);
      setRestoring(false);
      show(null); // the old account's screens go away first, so none of them refetches
      forgetEverything(queryClient);
      try {
        await leaving.current;
        await request(path, { method: "POST", body, asUser: as?.id, asCompany: as?.organization.id });
        const me = await request<Me>("/me");
        if (mine !== attempt.current) return;
        show(me);
      } finally {
        if (mine === attempt.current) setBusy(false);
      }
    },
    [queryClient, show],
  );

  const login = useCallback(
    (email: string, password: string) => authenticate("/auth/login", { email, password }),
    [authenticate],
  );

  const switchCompany = useCallback(
    async (id: number) => {
      if (!session) return;
      try {
        await authenticate("/auth/switch", { company_id: id }, session.me);
      } catch (failure) {
        // Refused (removed from it a moment ago), but still signed in where one was: go back there.
        const mine = ++attempt.current;
        const me = await request<Me>("/me").catch(() => null);
        if (mine === attempt.current) {
          show(me);
          setBusy(false);
        }
        throw failure;
      }
    },
    [authenticate, session, show],
  );

  const expire = useCallback(
    (account: string | undefined) => {
      // A late 401 of an earlier account must not sign out the present one.
      if (account !== undefined && account === current.current) logout("Your session ended. Sign in again.");
    },
    [logout],
  );

  const follow = useCallback(
    (account: string | undefined) => {
      if (account === undefined || account !== current.current) return; // already followed
      const mine = ++attempt.current;
      setBusy(true); // keeps the layout, as when switching accounts, instead of flashing the login page
      show(null);
      forgetEverything(queryClient);
      request<Me>("/me")
        .then((me) => {
          if (mine !== attempt.current) return;
          show(me);
          setNotice(`This browser was signed in as ${me.email} (${me.organization.name}) in another tab, so this tab shows that account now.`);
        })
        .catch(() => mine === attempt.current && setNotice("Your session ended. Sign in again."))
        .finally(() => mine === attempt.current && setBusy(false));
    },
    [queryClient, show],
  );

  return (
    <Context.Provider value={{ session, restoring, busy, notice, login, authenticate, switchCompany, logout, expire, follow }}>
      {children}
    </Context.Provider>
  );
}

export function useSession() {
  const context = useContext(Context);
  if (!context) throw new Error("useSession needs a SessionProvider");
  return context;
}

/** Requests of the signed-in account. A 401 ends the session and leads back to the login page. */
export function useApi() {
  const { session, expire, follow } = useSession();
  const user = session?.me.id;
  const company = session?.me.organization.id;
  const account = accountOf(session?.me);
  return useCallback(
    async <T,>(path: string, options: RequestOptions = {}): Promise<T> => {
      try {
        return await request<T>(path, { ...options, asUser: user, asCompany: company });
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) expire(account);
        if (error instanceof ApiError && error.accountChanged) follow(account);
        throw error;
      }
    },
    [user, company, account, expire, follow],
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
