import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createQueryClient } from "./queryClient";
import { QUIET_DASHBOARD } from "./testing";
import { SessionProvider, useApiQuery, useSession } from "./session";

const COMPANIES: Record<string, number> = { noor: 1, quds: 2 };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

let holdWarehouses: (() => void) | null; // releases a delayed answer
let delayNext: boolean;
let expired: boolean;
let lateRefusal: boolean;

beforeEach(() => {
  holdWarehouses = null;
  delayNext = false;
  expired = false;
  lateRefusal = false;
  // A tiny fake API: the token is the company name.
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    if (path === "/auth/login") {
      return json({ access_token: JSON.parse(init.body as string).email.split("@")[1].split(".")[0] });
    }
    const company = (init.headers as Record<string, string>).Authorization.split(" ")[1];
    if (path === "/me") {
      return json({ name: "Reem Abu Amro", email: `admin@${company}`, role: "admin", organization: { id: COMPANIES[company], name: company } });
    }
    if (expired) return json({ detail: "Invalid or missing token" }, 401);
    if (path === "/dashboard") return json(QUIET_DASHBOARD);
    if (delayNext) {
      delayNext = false;
      await new Promise<void>((release) => (holdWarehouses = release));
      if (lateRefusal) return json({ detail: "Invalid or missing token" }, 401);
    }
    return json([{ id: COMPANIES[company], name: `${company}-warehouse` }]);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

let session: ReturnType<typeof useSession>;
let client: QueryClient;
let shown: string[]; // every list that was ever on screen

function Warehouses() {
  const { data } = useApiQuery<{ name: string }[]>(["warehouses"], "/warehouses");
  const names = data?.map((w) => w.name).join() ?? "loading";
  shown.push(`${session.session?.me.organization.name}:${names}`);
  return <p>{names}</p>;
}

function Probe() {
  session = useSession();
  return session.session ? <Warehouses /> : <p>{session.notice ?? "signed out"}</p>;
}

// Two acts, as in a browser: the screens of the old account disappear before the new one arrives.
async function signIn(company: string) {
  let done!: Promise<void>;
  act(() => void (done = session.login(`admin@${company}.example.com`, "x")));
  await act(() => done);
}
const cached = () => JSON.stringify(client.getQueryCache().getAll().map((q) => [q.queryKey, q.state.data]));

function start() {
  shown = [];
  client = createQueryClient();
  render(
    <QueryClientProvider client={client}>
      <SessionProvider>
        <Probe />
      </SessionProvider>
    </QueryClientProvider>,
  );
}

test("switching company empties the cache and never shows the old company", async () => {
  start();
  await signIn("noor");
  await screen.findByText("noor-warehouse");

  await signIn("quds");
  await screen.findByText("quds-warehouse");

  expect(cached()).not.toContain("noor");
  // The second protection: the company is part of the key.
  expect(client.getQueryCache().getAll().map((q) => q.queryKey[0])).toEqual([COMPANIES.quds]);
  expect(shown.filter((s) => s.startsWith("quds:") && s.includes("noor"))).toEqual([]);
});

test("an answer for the old company that arrives after the switch is dropped", async () => {
  start();
  delayNext = true;
  await signIn("noor");
  await waitFor(() => expect(holdWarehouses).not.toBeNull());

  await signIn("quds");
  await screen.findByText("quds-warehouse");
  await act(async () => holdWarehouses!());

  expect(cached()).not.toContain("noor");
  expect(screen.queryByText("noor-warehouse")).toBeNull();
});

test("logging out empties the cache", async () => {
  start();
  await signIn("noor");
  await screen.findByText("noor-warehouse");
  act(() => session.logout());
  expect(cached()).toBe("[]");
});

test("a 401 signs out and says why", async () => {
  start();
  expired = true;
  await signIn("noor");
  await screen.findByText("Your session ended. Sign in again.");
  expect(cached()).toBe("[]");
});

test("a late 401 of the old account does not sign out the new one", async () => {
  start();
  delayNext = true;
  lateRefusal = true;
  await signIn("noor");
  await waitFor(() => expect(holdWarehouses).not.toBeNull());

  await signIn("quds");
  await screen.findByText("quds-warehouse");
  await act(async () => holdWarehouses!());

  expect(session.session?.me.organization.name).toBe("quds");
});
