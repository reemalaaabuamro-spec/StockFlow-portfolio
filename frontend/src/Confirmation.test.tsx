import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { stubApi } from "./testing";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

let sent: { method: string; path: string; body: unknown }[];
let codeWorks: boolean;
let confirmed: boolean;

beforeEach(() => {
  sent = [];
  codeWorks = true;
  confirmed = false;
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname } = new URL(url);
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    sent.push({ method: init.method ?? "GET", path: pathname, body });
    if (pathname === "/auth/confirm") {
      if (codeWorks && body.password !== "test-pass-123") return json({ detail: "Wrong password." }, 401);
      if (!codeWorks) return json({ detail: "This link is not valid or has expired" }, 404);
      confirmed = true;
      return new Response(null, { status: 204 });
    }
    if (pathname === "/auth/login") {
      return confirmed ? json({ access_token: "t" }) : json({ detail: "Email not confirmed" }, 403);
    }
    if (pathname === "/auth/resend-confirmation") return json({ detail: "If this address is waiting for confirmation, an email is on its way." }, 202);
    return json({});
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function start(path: string) {
  // StrictMode, as in main.tsx: it runs every effect twice, which would use a code up twice.
  render(
    <StrictMode>
      <QueryClientProvider client={createQueryClient()}>
        <SessionProvider>
          <MemoryRouter initialEntries={[path]}>
            <App />
          </MemoryRouter>
        </SessionProvider>
      </QueryClientProvider>
    </StrictMode>,
  );
  return userEvent.setup();
}

async function confirmWith(user: ReturnType<typeof userEvent.setup>, password: string) {
  await user.clear(await screen.findByLabelText("Password"));
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Confirm email" }));
}

const confirms = () => sent.filter((r) => r.path === "/auth/confirm");

test("the link and the password confirm with one POST and lead to the login page with the message", async () => {
  const user = start("/confirm#code=the-secret-code");
  await screen.findByRole("heading", { name: "Confirm your email" });
  expect(confirms()).toEqual([]); // opening the link changes nothing
  await confirmWith(user, "test-pass-123");

  await screen.findByRole("heading", { name: "Welcome back" });
  expect(screen.getByText("Email confirmed, please sign in.")).toBeTruthy();
  expect(confirms()).toEqual([{ method: "POST", path: "/auth/confirm", body: { code: "the-secret-code", password: "test-pass-123" } }]);
});

test("a wrong password is said and can be typed again", async () => {
  const user = start("/confirm#code=the-secret-code");
  await confirmWith(user, "not-my-password");
  await screen.findByText(/Wrong password/);
  await confirmWith(user, "test-pass-123");
  await screen.findByRole("heading", { name: "Welcome back" });
  expect(confirms()).toHaveLength(2);
});

test("a link that does not work offers a new email, asking for the address", async () => {
  codeWorks = false;
  const user = start("/confirm#code=old");
  await confirmWith(user, "test-pass-123");

  await screen.findByRole("heading", { name: "This link did not work" });
  await user.type(screen.getByLabelText("Your email address"), "sami@noor.example.com");
  await user.click(screen.getByRole("button", { name: "Resend email" }));

  await screen.findByText(/an email is on its way/);
  expect(sent.at(-1)).toEqual({ method: "POST", path: "/auth/resend-confirmation", body: { email: "sami@noor.example.com" } });
});

test("a link without a code sends nothing", async () => {
  start("/confirm");
  await screen.findByRole("heading", { name: "This link did not work" });
  expect(confirms()).toEqual([]);
});

test("signing in with an unconfirmed address says so and offers the email again", async () => {
  const user = start("/");
  await user.type(await screen.findByLabelText("Email"), "sami@noor.example.com");
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Sign in" }));

  await screen.findByText(/not confirmed yet/);
  await user.click(screen.getByRole("button", { name: "Resend email" }));

  await screen.findByText(/an email is on its way/);
  expect(sent.at(-1)?.body).toEqual({ email: "sami@noor.example.com" }); // the address already typed, not asked twice
});
