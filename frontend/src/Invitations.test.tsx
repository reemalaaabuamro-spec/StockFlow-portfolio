import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { signIn } from "./testing";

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
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const { pathname } = new URL(url);
    const method = init.method ?? "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    sent.push({ method, path: pathname, body });
    if (["/auth/login", "/auth/register", "/invitations/accept"].includes(pathname)) return json({ access_token: "t" }, 201);
    if (pathname === "/me") return json({ email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/invitations" && method === "POST") {
      open = [invitation];
      return json({ ...invitation, code: "the-secret-code" }, 201);
    }
    if (pathname === "/invitations/7") {
      open = [];
      return new Response(null, { status: 204 });
    }
    if (pathname === "/invitations") return json(open);
    if (pathname === "/orders/summary") return json({ payment_review: 0, shipping_review: 0, open_conflicts: 0 });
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

test("the login page leads to registering a company, which signs in", async () => {
  const user = start("/");
  await user.click(screen.getByRole("link", { name: "Create your company" }));
  await user.type(screen.getByLabelText("Company name"), "Noor");
  await user.type(screen.getByLabelText("Email"), "admin@noor.example.com");
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Create company" }));

  await screen.findByRole("heading", { name: "Orders" });
  expect(screen.queryByRole("button", { name: "Switch to quds" })).toBeTruthy(); // admin@noor is a demo account
  expect(posted("/auth/register")).toEqual({ organization_name: "Noor", email: "admin@noor.example.com", password: "test-pass-123" });
});

test("an invitation link sends its code with the address and password, and nothing else", async () => {
  const user = start("/join#code=the-secret-code");
  await user.type(screen.getByLabelText("Email"), "sami@noor.example.com");
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Join" }));

  await screen.findByRole("heading", { name: "Orders" });
  expect(posted("/invitations/accept")).toEqual({ code: "the-secret-code", email: "sami@noor.example.com", password: "test-pass-123" });
});

test("a link without a code offers no form", () => {
  start("/join");
  expect(screen.getByText(/has no invitation code/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Join" })).toBeNull();
});

test("an admin creates an invitation, gets the link once, and revoking removes it", async () => {
  const user = start("/team");
  await signIn(user);
  await user.type(await screen.findByLabelText("Email"), "sami@noor.example.com");
  await user.click(screen.getByRole("button", { name: "Create invitation" }));

  const link = (await screen.findByLabelText("Invitation link")) as HTMLInputElement;
  expect(link.value).toBe(`${window.location.origin}/join#code=the-secret-code`);
  expect(posted("/invitations")).toEqual({ email: "sami@noor.example.com", role: "employee" });

  await user.click(await screen.findByRole("button", { name: "Revoke invitation for sami@noor.example.com" }));
  await screen.findByText("No open invitations");
  expect(screen.queryByLabelText("Invitation link")).toBeNull(); // a revoked link is not offered any more
});
