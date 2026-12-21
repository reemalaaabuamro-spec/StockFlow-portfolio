import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, signIn, stubApi } from "./testing";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const conflict = {
  id: 3, order_id: 9, order_status: "payment_conflict", created_by: "employee@noor.example.com",
  reason: "declined_after_success", amount: "10.00", claimed_outcome: "declined", claimed_amount: "10.00",
  reference: "pay_abc", attempt_status: "succeeded", webhook_at: "2026-12-20T10:00:00",
  shipment: null, items: [], closed: null,
};

let role: string;
let open: (typeof conflict)[];
let notes: string[];
let alreadyClosed: boolean;

beforeEach(() => {
  role = "admin";
  open = [conflict];
  notes = [];
  alreadyClosed = false;
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "a@noor.example.com", role, organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/payment-conflicts") return role === "admin" ? json(open) : json({ detail: "Not allowed for your role" }, 403);
    if (pathname === "/payment-conflicts/3/close") {
      open = [];
      if (alreadyClosed) return json({ detail: "Conflict is already closed" }, 409);
      notes.push(JSON.parse(init.body as string).note);
      return json({});
    }
    return json({ items: [], next_cursor: null });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openPage() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={["/conflicts"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);
  return user;
}

test("closing needs a note, sends it, and the conflict leaves the list", async () => {
  const user = await openPage();
  const button = await screen.findByRole("button", { name: /Close conflict/ });
  expect((button as HTMLButtonElement).disabled).toBe(true);

  await user.type(screen.getByLabelText(/Note/), "Checked with the bank");
  await user.click(button);

  await screen.findByText("No open conflicts");
  expect(notes).toEqual(["Checked with the bank"]);
});

test("if another admin was faster, the list is read again", async () => {
  alreadyClosed = true;
  const user = await openPage();
  await user.type(await screen.findByLabelText(/Note/), "x");
  await user.click(screen.getByRole("button", { name: /Close conflict/ }));
  await screen.findByText("No open conflicts");
});

test("a manager has no link, and opening the address shows the server's refusal", async () => {
  role = "manager";
  await openPage();
  expect((await screen.findByRole("alert")).textContent).toContain("You are not allowed to do this.");
  expect(screen.queryByRole("link", { name: "Conflicts" })).toBeNull();
});
