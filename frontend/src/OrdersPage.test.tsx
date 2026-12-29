import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { signIn, stubApi } from "./testing";

const json = (body: unknown) => new Response(JSON.stringify(body));
const order = (id: number, status = "shipped") => ({ id, status, total_amount: "10.00", item_count: 1, created_at: "2026-12-20T10:00:00" });
let asked: string[]; // the query strings of GET /orders
let conflicts: number | null;
let lowStock: number;
let attention: { payment_review: number; shipping_review: number; payment_conflict: number };
let checklist: Record<string, boolean | null> | null;

beforeEach(() => {
  asked = [];
  conflicts = 2;
  lowStock = 0;
  attention = { payment_review: 3, shipping_review: 0, payment_conflict: 1 };
  checklist = null;
  stubApi(async (url: string) => {
    const { pathname, search, searchParams } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") {
      return json({ needs_attention: { ...attention, open_conflicts: conflicts }, low_stock: { below: 10, count: lowStock }, get_started: checklist });
    }
    asked.push(search);
    if (searchParams.getAll("status").includes("shipped") && !searchParams.get("cursor")) return json({ items: [], next_cursor: null });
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
  await signIn(user);
  await user.click(await screen.findByRole("button", { name: "All" }));
  await screen.findByText("#2");
  asked = asked.filter((search) => !search.startsWith("?limit=5&")); // the board, which opens first
  return user;
}

test("the board opens first and shows each order in the column of its stage", async () => {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(userEvent.setup());

  const waiting = await screen.findByRole("region", { name: "Needs you" });
  expect((await within(waiting).findByRole("link", { name: /^Order 2/ })).getAttribute("href")).toBe("/orders/2");
  expect(within(waiting).getByText("1+")).toBeTruthy(); // there are more than it shows
  expect(within(waiting).getByRole("link", { name: "See all" }).getAttribute("href")).toBe("/orders?tab=attention");
  expect(await within(screen.getByRole("region", { name: "Shipped" })).findByText("Nothing here")).toBeTruthy();
  expect([...asked].sort()).toEqual([
    "?limit=5&status=paid&status=shipping_pending",
    "?limit=5&status=payment_pending",
    "?limit=5&status=payment_review&status=shipping_review&status=payment_conflict",
    "?limit=5&status=shipped",
  ]);
});

test("Load more sends the cursor and keeps the earlier rows", async () => {
  const user = await openOrders();

  await user.click(screen.getByRole("button", { name: "Load more" }));

  await screen.findByText("#1");
  expect(screen.getByText("#2")).toBeTruthy();
  expect(asked).toEqual(["?limit=20", "?limit=20&cursor=next-1"]);
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
});

test("a tab starts from the first page, without the old cursor, and asks for all its statuses", async () => {
  const user = await openOrders();
  await user.click(screen.getByRole("button", { name: "Load more" }));
  await screen.findByText("#1");

  await user.click(screen.getByRole("button", { name: "Shipped" }));

  await screen.findByText("No orders here");
  expect(asked.at(-1)).toBe("?limit=20&status=shipped");
  expect(screen.queryByText("#2")).toBeNull();

  await user.click(screen.getByRole("button", { name: "Active" }));
  await screen.findByText("#2");
  expect(asked.at(-1)).toBe("?limit=20&status=payment_pending&status=paid&status=shipping_pending");

  await user.click(screen.getByRole("button", { name: /Needs attention/ }));
  await vi.waitFor(() => expect(asked.at(-1)).toBe("?limit=20&status=payment_review&status=shipping_review&status=payment_conflict"));
});

test("there are the board and four lists, and only Needs attention has a count", async () => {
  await openOrders();

  expect(screen.getAllByRole("button", { pressed: false }).map((b) => b.textContent).filter((t) => /^(Board|All|Active|Shipped|Needs attention)/.test(t ?? ""))).toEqual([
    "Board", "Active", "Shipped", "Needs attention4"]); // 3 payment reviews + 1 conflict order
  expect(screen.getByRole("button", { name: "All", pressed: true })).toBeTruthy();
});

test("a card with something waiting stands out, and one with nothing is plain", async () => {
  await openOrders();

  const waiting = await screen.findByRole("link", { name: /Payment review\s*3/ });
  expect(waiting.className).toContain("bg-secondary");
  expect(screen.getByRole("link", { name: /Shipping review\s*0/ }).className).not.toContain("bg-secondary");
  expect(screen.getByRole("link", { name: /Open conflicts\s*2/ }).getAttribute("href")).toBe("/conflicts");
  expect(screen.getByRole("link", { name: /Low stock/ }).getAttribute("href")).toBe("/inventory");
});

test("a card sends you to the tab of what it counts", async () => {
  const user = await openOrders();

  await user.click(await screen.findByRole("link", { name: /Payment review\s*3/ }));

  await vi.waitFor(() => expect(asked.at(-1)).toBe("?limit=20&status=payment_review&status=shipping_review&status=payment_conflict"));
});

test("with nothing waiting there is one green bar instead of zeros", async () => {
  attention = { payment_review: 0, shipping_review: 0, payment_conflict: 0 };
  conflicts = 0;
  await openOrders();

  await screen.findByText("All clear");
  expect(screen.queryByRole("link", { name: /Payment review/ })).toBeNull();
});

test("low stock alone is enough to make a card stand out", async () => {
  attention = { payment_review: 0, shipping_review: 0, payment_conflict: 0 };
  conflicts = 0;
  lowStock = 4;
  await openOrders();

  expect((await screen.findByRole("link", { name: /Low stock \(under 10\)\s*4/ })).className).toContain("bg-secondary");
  expect(screen.queryByText("All clear")).toBeNull();
});

test("without the right to see conflicts there is no conflicts card", async () => {
  conflicts = null;
  await openOrders();
  await screen.findByRole("link", { name: /Payment review\s*3/ });
  expect(screen.queryByText("Open conflicts")).toBeNull();
});

test("a new company sees the checklist with its steps ticked by the server, instead of an empty list", async () => {
  checklist = { warehouse: true, products: false, order: false, team: false };
  stubApi(async (url: string) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") {
      return json({ needs_attention: { payment_review: 0, shipping_review: 0, payment_conflict: 0, open_conflicts: 0 }, low_stock: { below: 10, count: 0 }, get_started: checklist });
    }
    return json({ items: [], next_cursor: null });
  });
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
  await signIn(user);

  const list = await screen.findByRole("region", { name: "Get started" });
  expect(within(list).getByText("1 of 4 done")).toBeTruthy();
  expect(within(list).getByRole("link", { name: "Add a warehouse" }).className).toContain("line-through");
  expect(within(list).getByRole("link", { name: "Add products, or upload a CSV file" }).getAttribute("href")).toBe("/products");
  expect(within(list).getByRole("link", { name: "Invite your team" }).getAttribute("href")).toBe("/team");
  expect(within(list).getByRole("link", { name: "Make your first order" }).getAttribute("href")).toBe("/orders/new");
  expect(screen.queryByText("No orders yet")).toBeNull();
});

test("the checklist is gone once everything is done, and the empty list says so", async () => {
  checklist = { warehouse: true, products: true, order: true, team: true };
  stubApi(async (url: string) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") {
      return json({ needs_attention: { payment_review: 0, shipping_review: 0, payment_conflict: 0, open_conflicts: 0 }, low_stock: { below: 10, count: 0 }, get_started: checklist });
    }
    return json({ items: [], next_cursor: null });
  });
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
  await signIn(user);

  await user.click(await screen.findByRole("button", { name: "All" }));
  await screen.findByText("No orders yet");
  expect(screen.queryByRole("region", { name: "Get started" })).toBeNull();
});

test("the sidebar has a green New order button, groups, and a count on Conflicts; the top greets by name", async () => {
  await openOrders();

  const button = screen.getByRole("link", { name: "New order" });
  expect(button.className).toContain("bg-primary");
  expect(button.getAttribute("href")).toBe("/orders/new");
  for (const group of ["Operations", "Catalog", "Admin"]) expect(screen.getByText(group)).toBeTruthy();
  expect((await screen.findByRole("link", { name: /Conflicts/ })).textContent).toContain("2");
  expect(screen.getByText(/^Good (morning|afternoon|evening), Reem$/)).toBeTruthy();
  expect(screen.queryByText("admin@noor.example.com")).toBeNull();
});
