import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";

const json = (body: unknown) => new Response(JSON.stringify(body));
const order = (id: number, status = "shipped") => ({ id, status, total_amount: "10.00", item_count: 1, created_at: "2026-12-20T10:00:00" });
let asked: string[]; // the query strings of GET /orders
let conflicts: number | null;

beforeEach(() => {
  asked = [];
  conflicts = 2;
  vi.stubGlobal("fetch", async (url: string) => {
    const { pathname, search, searchParams } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/orders/summary") return json({ payment_review: 3, shipping_review: 0, open_conflicts: conflicts });
    asked.push(search);
    if (searchParams.get("status") === "payment_failed") return json({ items: [], next_cursor: null });
    if (searchParams.get("cursor") === "next-1") return json({ items: [order(1)], next_cursor: null });
    return json({ items: [order(2)], next_cursor: "next-1" });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openOrders() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole("button", { name: "noor admin" }));
  await screen.findByText("#2");
  return user;
}

test("Load more sends the cursor and keeps the earlier rows", async () => {
  const user = await openOrders();

  await user.click(screen.getByRole("button", { name: "Load more" }));

  await screen.findByText("#1");
  expect(screen.getByText("#2")).toBeTruthy();
  expect(asked).toEqual(["?limit=20", "?limit=20&cursor=next-1"]);
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
});

test("a filter starts from the first page, without the old cursor", async () => {
  const user = await openOrders();
  await user.click(screen.getByRole("button", { name: "Load more" }));
  await screen.findByText("#1");

  await user.click(screen.getByRole("button", { name: "Payment failed" }));

  await screen.findByText("No orders with this status");
  expect(asked.at(-1)).toBe("?limit=20&status=payment_failed");
  expect(screen.queryByText("#2")).toBeNull();
});

test("the cards show what needs a person, and one filters the list", async () => {
  const user = await openOrders();
  const card = await screen.findByRole("button", { name: /Payment review\s*3/ });
  expect(screen.getByText("Open conflicts").parentElement?.textContent).toBe("Open conflicts2");

  await user.click(card);

  await vi.waitFor(() => expect(asked.at(-1)).toBe("?limit=20&status=payment_review"));
});

test("without the right to see conflicts there is no conflicts card", async () => {
  conflicts = null;
  await openOrders();
  await screen.findByRole("button", { name: /Payment review\s*3/ });
  expect(screen.queryByText("Open conflicts")).toBeNull();
});
