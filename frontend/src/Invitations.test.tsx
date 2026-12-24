import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { signIn, stubApi } from "./testing";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const invitation = {
  id: 7,
  email: "sami@noor.example.com",
  role: "employee",
  created_at: "2026-12-20T10:00:00",
  expires_at: "2026-12-23T10:00:00",
};

let sent: { method: string; path: string; body: unknown }[];
let open: (typeof invitation)[];

beforeEach(() => {
  sent = [];
  open = [];
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname } = new URL(url);
    const method = init.method ?? "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    sent.push({ method, path: pathname, body });
    if (pathname === "/auth/register") return json({ detail: "Check your email to confirm the address." }, 202);
    if (pathname === "/auth/resend-confirmation") return json({ detail: "If this address is waiting for confirmation, an email is on its way." }, 202);
    if (["/auth/login", "/invitations/accept"].includes(pathname)) return json({ access_token: "t" }, 201);
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/invitations" && method === "POST") {
      open = [invitation];
      return json({ ...invitation, code: "the-secret-code", emailed: true }, 201);
    }
    if (pathname === "/invitations/7") {
      open = [];
      return new Response(null, { status: 204 });
    }
    if (pathname === "/invitations") return json(open);
    if (pathname === "/members") return json([]);
    if (pathname === "/dashboard") return json({ needs_attention: { payment_review: 0, shipping_review: 0, payment_conflict: 0, open_conflicts: 0 }, low_stock: { below: 10, count: 0 }, get_started: null });
    return json({ items: [], next_cursor: null });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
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

const posted = (path: string) => sent.find((r) => r.method === "POST" && r.path === path)?.body;

test("registering asks to check the email and does not sign in; the email can be sent again", async () => {
  const user = start("/");
  await user.click(await screen.findByRole("link", { name: "Create your company" }));
  await user.type(screen.getByLabelText("Company name"), "Noor");
  await user.type(screen.getByLabelText("Your name"), "Reem");
  await user.type(screen.getByLabelText("Email"), "admin@noor.example.com");
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Create company" }));

  await screen.findByRole("heading", { name: "Check your email" });
  expect(screen.getByText(/admin@noor.example.com/)).toBeTruthy();
  expect(posted("/auth/register")).toEqual({ organization_name: "Noor", name: "Reem", email: "admin@noor.example.com", password: "test-pass-123" });
  expect(sent.some((r) => r.path === "/me")).toBe(false); // nothing was signed in

  await user.click(screen.getByRole("button", { name: "Resend email" }));
  await screen.findByText(/an email is on its way/);
  expect(posted("/auth/resend-confirmation")).toEqual({ email: "admin@noor.example.com" });
});

test("an invitation link sends its code with the address and password, and nothing else", async () => {
  const user = start("/join#code=the-secret-code");
  await user.type(await screen.findByLabelText("Your name"), "Sami");
  await user.type(screen.getByLabelText("Email"), "sami@noor.example.com");
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Join" }));

  await screen.findByRole("heading", { name: "Orders" });
  expect(posted("/invitations/accept")).toEqual({ code: "the-secret-code", name: "Sami", email: "sami@noor.example.com", password: "test-pass-123" });
});

test("a link without a code offers no form", async () => {
  start("/join");
  expect(await screen.findByText(/has no invitation code/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Join" })).toBeNull();
});

test("an admin creates an invitation, gets the link once, and revoking removes it", async () => {
  const user = start("/team");
  await signIn(user);
  await user.type(await screen.findByLabelText("Email"), "sami@noor.example.com");
  await user.click(screen.getByRole("button", { name: "Create invitation" }));

  const link = (await screen.findByLabelText("Invitation link")) as HTMLInputElement;
  expect(screen.getByText(/We emailed sami@noor.example.com/)).toBeTruthy();
  expect(link.value).toBe(`${window.location.origin}/join#code=the-secret-code`);
  expect(posted("/invitations")).toEqual({ email: "sami@noor.example.com", role: "employee" });

  await user.click(await screen.findByRole("button", { name: "Revoke invitation for sami@noor.example.com" }));
  await screen.findByText("No open invitations");
  expect(screen.queryByLabelText("Invitation link")).toBeNull(); // a revoked link is not offered any more
});
