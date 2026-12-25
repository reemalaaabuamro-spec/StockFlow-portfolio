import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ACCOUNT_CHANGED } from "./api";
import { createQueryClient } from "./queryClient";
import { QUIET_DASHBOARD } from "./testing";
import { SessionProvider, useApiQuery, useSession } from "./session";

const COMPANIES: Record<string, number> = { noor: 1, quds: 2 };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

let holdWarehouses: (() => void) | null; // releases a delayed answer
let holdLogout: (() => void) | null;
let delayNext: boolean;
let delayLogout: boolean;
let expired: boolean;
let lateRefusal: boolean;
let cookie: string | null; // the company whose session cookie this browser holds, as the server sees it
let sent: { path: string; expectedUser?: string; credentials?: RequestCredentials; at: string }[];

const company = () => cookie!;
const me = () => ({ id: COMPANIES[company()], name: "Reem Abu Amro", email: `admin@${company()}`, role: "admin", organization: { id: COMPANIES[company()], name: company() } });

beforeEach(() => {
  holdWarehouses = null;
  holdLogout = null;
  delayNext = false;
  delayLogout = false;
  expired = false;
  lateRefusal = false;
  cookie = null;
  sent = [];
  // A tiny fake API with a cookie: logging in sets it to the company, logging out removes it.
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname;
    const headers = (init.headers ?? {}) as Record<string, string>;
    sent.push({ path, expectedUser: headers["X-Expected-User"], credentials: init.credentials, at: `${cookie}` });
    if (path === "/auth/login") {
      cookie = JSON.parse(init.body as string).email.split("@")[1].split(".")[0];
      return json({ token_type: "cookie" });
    }
    if (path === "/auth/logout") {
      if (delayLogout) await new Promise<void>((release) => (holdLogout = release));
      cookie = null;
      return new Response(null, { status: 204 });
    }
    if (cookie === null) return json({ detail: "Invalid or missing token" }, 401);
    if (path === "/me") return json(me());
    if (expired) return json({ detail: "Invalid or missing token" }, 401);
    // As the API does: the account a tab expects must be the cookie's.
    if (headers["X-Expected-User"] !== String(COMPANIES[company()])) {
      return json({ detail: ACCOUNT_CHANGED }, 409);
    }
    if (path === "/dashboard") return json(QUIET_DASHBOARD);
    const asked = company();
    if (delayNext) {
      delayNext = false;
      await new Promise<void>((release) => (holdWarehouses = release));
      if (lateRefusal) return json({ detail: "Invalid or missing token" }, 401);
    }
    return json([{ id: COMPANIES[asked], name: `${asked}-warehouse` }]);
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
  if (session.restoring) return <p>restoring</p>;
  return session.session ? (
    <>
      {session.notice && <p>{session.notice}</p>}
      <Warehouses />
    </>
  ) : (
    <p>{session.notice ?? "signed out"}</p>
  );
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

test("a refresh keeps the session: the cookie is still there, so the page asks whose it is", async () => {
  cookie = "noor"; // signed in before the refresh
  start();
  expect(screen.getByText("restoring")).toBeTruthy(); // not the login page while asking
  await screen.findByText("noor-warehouse");
  expect(sent[0]).toMatchObject({ path: "/me", expectedUser: undefined }); // whose is it? nothing to expect yet
});

test("without a cookie the page ends signed out", async () => {
  start();
  await screen.findByText("signed out");
});

test("every request sends the cookie and names the account the screen shows", async () => {
  start();
  await signIn("noor");
  await screen.findByText("noor-warehouse");
  const warehouses = sent.find((r) => r.path === "/warehouses")!;
  expect(warehouses).toMatchObject({ expectedUser: String(COMPANIES.noor), credentials: "include" });
  expect(sent.every((r) => r.credentials === "include")).toBe(true);
});

test("logging out asks the API to remove the cookie, which the page cannot", async () => {
  start();
  await signIn("noor");
  await screen.findByText("noor-warehouse");
  act(() => session.logout());
  await waitFor(() => expect(cookie).toBeNull());
  expect(sent.some((r) => r.path === "/auth/logout")).toBe(true);
});

test("a login right after a logout waits for it, so the late logout cannot remove the new cookie", async () => {
  start();
  await signIn("noor");
  await screen.findByText("noor-warehouse");
  delayLogout = true;
  act(() => session.logout());
  await waitFor(() => expect(holdLogout).not.toBeNull());

  let done!: Promise<void>;
  act(() => void (done = session.login("admin@quds.example.com", "x")));
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(sent.filter((r) => r.path === "/auth/login")).toHaveLength(1); // only noor's: quds waits
  await act(async () => holdLogout!());
  await act(() => done);

  expect(cookie).toBe("quds");
  await screen.findByText("quds-warehouse");
});

test("a tab showing an account that another tab replaced follows the new one, from an empty cache", async () => {
  start();
  await signIn("noor");
  await screen.findByText("noor-warehouse");

  cookie = "quds"; // another tab of this browser signed in to Quds
  await act(() => client.refetchQueries());

  await screen.findByText("quds-warehouse");
  expect(screen.getByText(/signed in as admin@quds \(.*\) in another tab/)).toBeTruthy();
  expect(session.session?.me.organization.name).toBe("quds");
  expect(cached()).not.toContain("noor");
  expect(shown.filter((s) => s.startsWith("quds:") && s.includes("noor"))).toEqual([]);
});
