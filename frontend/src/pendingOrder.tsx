import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { ApiError } from "./api";
import { useApi, useSession } from "./session";

export interface OrderBody {
  warehouse_id: number;
  payment_token: string;
  items: { product_id: number; quantity: number }[];
}

/** One order on its way. The key belongs to this exact content, for as long as we do not know the outcome. */
export interface Pending {
  key: string;
  body: OrderBody;
  sending: boolean;
  error: ApiError | null;
}

/** Did the server surely create nothing? Only then may the content change (and get a new key). */
export function surelyNotCreated(error: ApiError) {
  if (error.status === 0 || error.status >= 500) return false; // no answer, or it broke somewhere
  if (error.status === 401) return false; // says nothing about an earlier try
  if (error.status === 409 && error.retryAfter) return false; // the first try is still being processed
  return true;
}

interface Store {
  pending: Pending | null;
  /** The last refusal, shown above the unlocked form. */
  refusal: ApiError | null;
  /** Sends a new order, or sends the pending one again. Resolves with the id if it now exists. */
  send(body: OrderBody): Promise<number | null>;
}

const Context = createContext<Store | null>(null);

/**
 * Above the screens, so that leaving the form (or signing in again after a 401) does not lose the key.
 * Kept per account: the other company never sees it. In memory only, so a refresh does lose it.
 */
export function PendingOrderProvider({ children }: { children: ReactNode }) {
  const { session } = useSession();
  const api = useApi();
  const account = session?.me.email ?? "";
  const [all, setAll] = useState<Record<string, Pending | undefined>>({});
  const [refusals, setRefusals] = useState<Record<string, ApiError | null>>({});
  const current = useRef<Record<string, Pending | undefined>>({}); // read at once, so two clicks send once

  function set(owner: string, value: Pending | undefined) {
    current.current[owner] = value;
    setAll((before) => ({ ...before, [owner]: value }));
  }

  async function send(body: OrderBody) {
    const owner = account;
    const before = current.current[owner];
    if (before?.sending) return null;
    // A pending order is repeated exactly: same key, same content, whatever the caller passed.
    const attempt: Pending = { key: before?.key ?? crypto.randomUUID(), body: before?.body ?? body, sending: true, error: null };
    set(owner, attempt);
    setRefusals((all) => ({ ...all, [owner]: null }));
    try {
      const order = await api<{ id: number }>("/orders", {
        method: "POST",
        body: attempt.body,
        headers: { "Idempotency-Key": attempt.key },
      });
      set(owner, undefined);
      return order.id;
    } catch (failure) {
      const error = failure as ApiError;
      if (surelyNotCreated(error)) {
        set(owner, undefined);
        setRefusals((all) => ({ ...all, [owner]: error }));
      } else {
        set(owner, { ...attempt, sending: false, error });
      }
      return null;
    }
  }

  const unknown = Object.values(all).some(Boolean);
  useEffect(() => {
    if (!unknown) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault(); // closing now would lose the key
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unknown]);

  return (
    <Context.Provider value={{ pending: all[account] ?? null, refusal: refusals[account] ?? null, send }}>
      {children}
    </Context.Provider>
  );
}

export function usePendingOrder() {
  const store = useContext(Context);
  if (!store) throw new Error("usePendingOrder needs a PendingOrderProvider");
  return store;
}
