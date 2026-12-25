import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, signIn, stubApi } from "./testing";

/** A forgotten password, the members of a company, and a notification that failed. */

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

let sent: { method: string; path: string; body: unknown }[];
let role: string;
let members: { id: number; name: string; email: string; role: string }[];
let notification: string;
let codeWorks: boolean;

beforeEach(() => {
  sent = [];
  role = "admin";
  notification = "failed";
  codeWorks = true;
  members = [
    { id: 1, name: "Layla", email: "admin@noor.example.com", role: "admin" },
    { id: 2, name: "Sami", email: "sami@noor.example.com", role: "employee" },
  ];
  stubApi(async (url, init) => {
    const { pathname } = new URL(url);
    const method = init.method ?? "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    if (method !== "GET") sent.push({ method, path: pathname, body });
    if (pathname === "/auth/register") return json({ detail: "Your company is ready. Sign in.", confirmed: true }, 202);
    if (pathname === "/auth/login") return json({ token_type: "cookie" });
    if (pathname === "/auth/forgot-password") return json({ detail: "If this address has an account, an email with a link is on its way." }, 202);
    if (pathname === "/auth/reset-password") return codeWorks ? new Response(null, { status: 204 }) : json({ detail: "expired" }, 404);
    if (pathname === "/me") return json({ id: 1, name: "Layla", email: "admin@noor.example.com", role, organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/members") return json(members);
    if (pathname === "/members/2" && method === "PUT") {
      members[1].role = body.role;
      return json(members[1]);
    }
    if (pathname === "/members/2") {
      members = members.slice(0, 1);
      return new Response(null, { status: 204 });
    }
    if (pathname === "/invitations") return json([]);
    if (pathname === "/orders/7/notification/retry") notification = "pending";
    if (pathname.startsWith("/orders/7")) {
      const at = "2026-12-20T10:00:00";
      return json({ id: 7, status: "shipped", created_at: at, payment_finished_at: at, shipping_queued_at: at, shipped_at: at,
        items: [], total_amount: "1.00", tracking_number: "TRK-1", notification });
    }
    return json({ items: [], next_cursor: null });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

function start(path: string) {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  return userEvent.setup();
}

test("a forgotten password: ask for the link from the login page", async () => {
  const user = start("/");
  await user.click(await screen.findByRole("link", { name: "Forgot your password?" }));
  await user.type(screen.getByLabelText("Email"), "sami@noor.example.com");
  await user.click(screen.getByRole("button", { name: "Send the link" }));
  await screen.findByText(/an email with a link is on its way/);
  expect(sent).toEqual([{ method: "POST", path: "/auth/forgot-password", body: { email: "sami@noor.example.com" } }]);
});

test("the link changes the password and leads to the login page", async () => {
  const user = start("/reset#code=the-secret-code");
  await user.type(await screen.findByLabelText("Password"), "brand-new-456");
  await user.click(screen.getByRole("button", { name: "Change password" }));
  await screen.findByRole("heading", { name: "Welcome back" });
  expect(screen.getByText("Password changed, please sign in.")).toBeTruthy();
  expect(sent).toEqual([{ method: "POST", path: "/auth/reset-password", body: { code: "the-secret-code", password: "brand-new-456" } }]);
});

test("a link that does not work offers a new one", async () => {
  codeWorks = false;
  const user = start("/reset#code=old");
  await user.type(await screen.findByLabelText("Password"), "brand-new-456");
  await user.click(screen.getByRole("button", { name: "Change password" }));
  await user.click(await screen.findByRole("link", { name: "Ask for a new link" }));
  await screen.findByRole("heading", { name: "Forgot your password?" });
});

test("an admin changes a role and removes a member, after confirming, but not themselves", async () => {
  const user = start("/team");
  await signIn(user);
  await user.selectOptions(await screen.findByLabelText("Role of Sami"), "manager");
  await waitFor(() => expect((screen.getByLabelText("Role of Sami") as HTMLSelectElement).value).toBe("manager"));
  expect(sent.at(-1)).toEqual({ method: "PUT", path: "/members/2", body: { role: "manager" } });

  const mine = screen.getByText("(you)").closest("tr")!;
  expect(within(mine).queryByRole("button")).toBeNull();
  await waitFor(() => expect((screen.getByRole("button", { name: "Remove Sami" }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole("button", { name: "Remove Sami" }));
  expect(sent.at(-1)!.method).toBe("PUT"); // nothing sent yet
  await user.click(screen.getByRole("button", { name: "Confirm remove Sami" }));
  await waitFor(() => expect(screen.queryByText("sami@noor.example.com")).toBeNull());
  expect(sent.at(-1)).toMatchObject({ method: "DELETE", path: "/members/2" });
});

test("an admin sends a failed notification again, with a note", async () => {
  const user = start("/orders/7");
  await signIn(user);
  await user.type(await screen.findByLabelText("Note"), "receiver fixed");
  await user.click(screen.getByRole("button", { name: "Send again" }));
  await screen.findByText("Customer notification: on its way");
  expect(sent.at(-1)).toEqual({ method: "POST", path: "/orders/7/notification/retry", body: { note: "receiver fixed" } });
});

test("an employee sees that it failed but gets no button", async () => {
  role = "employee";
  const user = start("/orders/7");
  await signIn(user);
  await screen.findByText("An admin can send it again.");
  expect(screen.queryByRole("button", { name: "Send again" })).toBeNull();
});

test("in the public demo a new company leads to the login page, and the page says what is different", async () => {
  vi.stubEnv("VITE_LIVE_DEMO", "true");
  const user = start("/");
  expect((await screen.findByRole("note")).textContent).toContain("demo-pass-123");
  await user.click(screen.getByRole("link", { name: "Create your company" }));
  expect(screen.getByRole("note").textContent).toContain("erased");
  await user.type(screen.getByLabelText("Company name"), "Mine");
  await user.type(screen.getByLabelText("Your name"), "Layla");
  await user.type(screen.getByLabelText("Email"), "me@x.example.com");
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Create company" }));
  await screen.findByText("Your company is ready. Sign in.");
  expect((screen.getByLabelText("Email") as HTMLInputElement).value).toBe("me@x.example.com");
  expect(sent.map((r) => r.path)).toEqual(["/auth/register"]); // not signed in yet
});
