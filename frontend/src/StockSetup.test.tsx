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
let role: string;
let warehouses: { id: number; name: string }[];
let sent: { method: string; path: string; body: unknown }[];

beforeEach(() => {
  role = "admin";
  warehouses = [];
  sent = [];
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname } = new URL(url);
    const method = init.method ?? "GET";
    if (method !== "GET" && pathname !== "/auth/login") sent.push({ method, path: pathname, body: JSON.parse((init.body as string) ?? "null") });
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "a@noor.example.com", role, organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/warehouses" && method === "POST") {
      warehouses = [{ id: 5, name: "Main" }];
      return json({ id: 5, name: "Main" }, 201);
    }
    if (pathname === "/warehouses") return json(warehouses);
    if (pathname === "/warehouses/5/receive") return json({ quantity: 12 });
    if (pathname === "/warehouses/5/stock") return json([{ product_id: 9, sku: "L-1", name: "Laptop", price: "1.00", quantity: 2 }]);
    return json({ detail: "unexpected " + pathname }, 500);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function open() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={["/inventory"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);
  return user;
}

test("a company without a warehouse can add one, and then sees its stock", async () => {
  const user = await open();
  await screen.findByText("No warehouses yet");

  await user.type(screen.getByLabelText("New warehouse"), "Main");
  await user.click(screen.getByRole("button", { name: "Add warehouse" }));

  await screen.findByText("Laptop");
  expect(sent).toEqual([{ method: "POST", path: "/warehouses", body: { name: "Main" } }]);
});

test("receiving sends the product and the quantity to the warehouse that is shown", async () => {
  warehouses = [{ id: 5, name: "Main" }];
  const user = await open();

  await user.type(await screen.findByLabelText("Quantity to receive of Laptop"), "10");
  await user.click(screen.getByRole("button", { name: "Receive Laptop" }));

  await vi.waitFor(() => expect(sent).toEqual([{ method: "POST", path: "/warehouses/5/receive", body: { product_id: 9, quantity: 10 } }]));
});

test("an employee can only look: no form to add or receive", async () => {
  role = "employee";
  warehouses = [{ id: 5, name: "Main" }];
  await open();

  await screen.findByText("Laptop");
  expect(screen.queryByLabelText("New warehouse")).toBeNull();
  expect(screen.queryByRole("button", { name: "Receive Laptop" })).toBeNull();
});
