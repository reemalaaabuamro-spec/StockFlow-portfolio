import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, signIn, stubApi } from "./testing";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const move = (id: number, change: number, reason: string, order_id: number | null = null) => ({
  id, product_id: 5, product_sku: "LAP-1", product_name: "Laptop", warehouse_id: 2, warehouse_name: "Main",
  change, reason, order_id, created_at: "2026-12-20T10:00:00",
});
let asked: string[]; // query strings of GET /stock-movements

beforeEach(() => {
  asked = [];
  stubApi(async (url: string) => {
    const { pathname, search, searchParams } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/warehouses") return json([{ id: 2, name: "Main" }]);
    if (pathname === "/warehouses/2/stock") {
      return json([{ product_id: 5, sku: "LAP-1", name: "Laptop", price: "1.00", quantity: 3 }]);
    }
    if (pathname !== "/stock-movements") return json({ detail: "unexpected " + pathname }, 500);
    asked.push(search);
    if (searchParams.get("product_id") === "404") return json({ detail: "Product not found" }, 404);
    if (searchParams.get("cursor") === "older") return json({ items: [move(1, 100, "receipt")], next_cursor: null });
    if (searchParams.get("warehouse_id")) return json({ items: [move(4, 10, "receipt")], next_cursor: null });
    return json({ items: [move(3, -3, "order", 77), move(2, 4, "release", 77)], next_cursor: "older" });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** again: the page is opened once more in the same browser, so its cookie is still there and no login is needed. */
async function open(address: string, { again = false } = {}) {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={[address]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  if (!again) await signIn(user);
  return user;
}

test("a product history shows signed changes, the reason and the order, and Load more keeps the earlier rows", async () => {
  const user = await open("/movements?product=5");

  await screen.findByText("-3");
  expect(screen.getByRole("heading", { name: "History of Laptop" })).toBeTruthy();
  expect(screen.getByText("+4")).toBeTruthy();
  expect(screen.getByText("Order failed, stock returned")).toBeTruthy();
  expect(screen.getAllByRole("link", { name: "#77" })[0].getAttribute("href")).toBe("/orders/77");
  expect(screen.getAllByText("Main").length).toBe(2); // the warehouse column

  await user.click(screen.getByRole("button", { name: "Load more" }));

  await screen.findByText("+100");
  expect(screen.getByText("-3")).toBeTruthy();
  expect(asked).toEqual(["?product_id=5&limit=50", "?product_id=5&limit=50&cursor=older"]);
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
});

test("a warehouse history shows the product", async () => {
  await open("/movements?warehouse=2");

  const row = (await screen.findByText("+10")).closest("tr")!;
  expect(within(row).getByText("Laptop")).toBeTruthy();
  expect(within(row).getByText("LAP-1")).toBeTruthy();
  expect(asked).toEqual(["?warehouse_id=2&limit=50"]);
});

test("the server needs exactly one filter, so with none or both nothing is asked", async () => {
  await open("/movements");
  await screen.findByText("Choose what to look at");
  cleanup();
  await open("/movements?product=5&warehouse=2", { again: true });
  await screen.findByText("Choose what to look at");
  expect(asked).toEqual([]);
});

test("another company's product shows the server's not found", async () => {
  await open("/movements?product=404");

  await screen.findByText(/Product not found/);
});

test("the stock page links to the history of a product and of the warehouse", async () => {
  await open("/inventory?warehouse=2");

  const product = await screen.findByRole("link", { name: "History of Laptop" });
  expect(product.getAttribute("href")).toBe("/movements?product=5");
  expect(screen.getByRole("link", { name: "Warehouse history" }).getAttribute("href")).toBe("/movements?warehouse=2");
});
