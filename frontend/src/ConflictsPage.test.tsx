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
  shipment: null as { status: string; tracking_number: string | null } | null, items: [],
  decision: null as string | null, closed: null as { by: string; at: string; note: string } | null,
};
const mismatch = { ...conflict, reason: "amount_mismatch", order_status: "payment_pending", claimed_amount: "0.01" };

let role: string;
let open: (typeof conflict)[];
let notes: unknown[];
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
      notes.push(JSON.parse(init.body as string));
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

const disabled = (name: RegExp) => (screen.getByRole("button", { name }) as HTMLButtonElement).disabled;

test("an amount mismatch is closed with a note only, and leaves the list", async () => {
  open = [mismatch];
  const user = await openPage();
  const button = await screen.findByRole("button", { name: /Close conflict/ });
  expect((button as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByRole("button", { name: /Continue order/ })).toBeNull();

  await user.type(screen.getByLabelText(/Note/), "Checked with the bank");
  await user.click(button);

  await screen.findByText("No open conflicts");
  expect(notes).toEqual([{ note: "Checked with the bank" }]);
});

test("a conflict that holds its order is closed by continuing or cancelling it", async () => {
  const user = await openPage();
  await screen.findByRole("button", { name: /Continue order/ });
  expect(screen.queryByRole("button", { name: /Close conflict/ })).toBeNull();
  expect([disabled(/Continue order/), disabled(/Cancel order/)]).toEqual([true, true]);
  expect(screen.getByText(/The stock comes back and the shipment is cancelled/)).toBeTruthy();

  await user.type(screen.getByLabelText(/Note/), "Decline confirmed");
  await user.click(screen.getByRole("button", { name: /Cancel order/ }));

  await screen.findByText("No open conflicts");
  expect(notes).toEqual([{ note: "Decline confirmed", decision: "cancel" }]);
});

test.each([
  ["sent", /already be at the shipping provider/],
  ["needs_review", /Resolve the shipping review first/],
])("cancel is off while the shipment is %s, and says why", async (status, why) => {
  open = [{ ...conflict, shipment: { status, tracking_number: null } }];
  const user = await openPage();
  await user.type(await screen.findByLabelText(/Note/), "x");
  expect([disabled(/Continue order/), disabled(/Cancel order/)]).toEqual([false, true]);
  expect(screen.getByText(why)).toBeTruthy();
});

test.each([
  ["created", true],
  ["sent", true],
  ["needs_review", false],
  ["pending", false],
])("with the shipment %s, Continue says the money is still missing: %s", async (status, missing) => {
  open = [{ ...conflict, shipment: { status, tracking_number: null } }];
  await openPage();
  await screen.findByRole("button", { name: /Continue order/ });
  expect(screen.queryByText(/collect the payment or arrange a return outside StockFlow/) !== null).toBe(missing);
  expect(screen.queryByText(/The payment stands/) !== null).toBe(!missing);
});

test("closed before decisions with its order still held: it can still be decided", async () => {
  const at = "2026-12-20T11:00:00";
  open = [
    { ...conflict, closed: { by: "a@noor.example.com", at, note: "old close" } },
    // decided already; its order is held again by a later conflict, so only the decision says it is done
    { ...conflict, id: 4, order_id: 10, decision: "cancel", closed: { by: "a@noor.example.com", at, note: "done" } },
  ];
  const user = await openPage();
  await screen.findByText(/Closed before decisions existed/);
  expect(screen.getByText(/order cancelled/)).toBeTruthy(); // the decided one says what was decided
  expect(screen.getAllByRole("button", { name: /Continue order/ })).toHaveLength(1);

  await user.type(screen.getByLabelText(/Note/), "late");
  await user.click(screen.getByRole("button", { name: /Continue order/ }));
  await screen.findByText("No open conflicts");
  expect(notes).toEqual([{ note: "late", decision: "continue" }]);
});

test("if another admin was faster, the list is read again", async () => {
  alreadyClosed = true;
  const user = await openPage();
  await user.type(await screen.findByLabelText(/Note/), "x");
  await user.click(screen.getByRole("button", { name: /Continue order/ }));
  await screen.findByText("No open conflicts");
});

test("a manager has no link, and opening the address shows the server's refusal", async () => {
  role = "manager";
  await openPage();
  expect((await screen.findByRole("alert")).textContent).toContain("You are not allowed to do this.");
  expect(screen.queryByRole("link", { name: "Conflicts" })).toBeNull();
});
