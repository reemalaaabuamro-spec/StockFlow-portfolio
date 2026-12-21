import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { steps, type Timeline } from "./OrderStepper";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, signIn, stubApi } from "./testing";

const json = (body: unknown) => new Response(JSON.stringify(body));
const at = "2026-12-20T10:00:00";
const order = (status: Timeline["status"], paid = false): Timeline => ({
  status,
  created_at: at,
  payment_finished_at: paid ? at : null,
  shipping_queued_at: paid ? at : null,
  shipped_at: status === "shipped" ? at : null,
});

let answers: Timeline[];
let asked: number;

beforeEach(() => {
  asked = 0;
  stubApi(async (url: string) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    asked += 1;
    return json({ ...answers[Math.min(asked, answers.length) - 1], id: 7, items: [], total_amount: "1.00", tracking_number: null });
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

test("polls while the order moves and stops when it has arrived", async () => {
  answers = [order("payment_pending"), order("shipping_pending", true), order("shipped", true)];
  // A fake clock: the test no longer waits for real seconds, so a busy machine cannot make it late.
  // It only moves when we move it (and with real time while userEvent types, so sign-in still works).
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) });
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={["/orders/7"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);

  await screen.findByText("Order details.");
  // Two polls (1 s each) carry it from payment_pending to shipped; the third answer is the last one.
  await vi.advanceTimersByTimeAsync(2000);
  await vi.waitFor(() => expect(asked).toBe(3));
  // Arrived: ten more seconds of the clock, and nobody asks again.
  await vi.advanceTimersByTimeAsync(10000);
  expect(asked).toBe(3);
}, 30000);

test("each status marks the right step", () => {
  const states = (o: Timeline) => steps(o).map((s) => s.state);
  expect(states(order("payment_pending"))).toEqual(["done", "current", "waiting", "waiting"]);
  expect(states(order("shipping_pending", true))).toEqual(["done", "done", "current", "waiting"]);
  expect(states(order("shipped", true))).toEqual(["done", "done", "done", "done"]);
  expect(states(order("payment_failed"))).toEqual(["done", "failed", "waiting", "waiting"]);
  expect(states(order("payment_review"))).toEqual(["done", "attention", "waiting", "waiting"]);
  expect(states(order("shipping_review", true))).toEqual(["done", "done", "attention", "waiting"]);
  expect(states(order("payment_conflict", true))).toEqual(["done", "done", "attention", "waiting"]);
});
