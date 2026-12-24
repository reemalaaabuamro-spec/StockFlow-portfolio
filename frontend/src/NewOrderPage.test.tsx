import { QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, signIn, stubApi } from "./testing";

const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

type Answer = "lost" | "ok" | "no-stock" | "still-processing" | "expired";
let answers: Answer[]; // one per POST /orders, then "ok"
let posts: { key: string; body: string; company: string }[];
let release: (() => void) | null;
let hold: boolean;
let many: boolean; // more products than the lists show

beforeEach(() => {
  answers = [];
  posts = [];
  hold = false;
  many = false;
  release = null;
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname, searchParams } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: JSON.parse(init.body as string).email.split("@")[1].split(".")[0] });
    const headers = init.headers as Record<string, string>;
    const company = account!.split("@")[1].split(".")[0]; // whose the cookie is
    if (pathname === "/me") {
      return json({ id: company === "noor" ? 1 : 2, name: "Reem Abu Amro", email: `admin@${company}.example.com`, role: "admin", organization: { id: company === "noor" ? 1 : 2, name: company } });
    }
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/warehouses") return json([{ id: 1, name: "Main" }]);
    if (pathname.endsWith("/stock") && searchParams.get("q") === "rare") {
      return json([{ product_id: 900, name: "Rare part", sku: "Z-900", price: "7.00", quantity: 3 }]);
    }
    if (pathname.endsWith("/stock") && many) {
      return json(Array.from({ length: 100 }, (_, i) => ({ product_id: i + 1, name: i === 4 ? "Laptop" : `Item ${i}`, sku: `S-${i}`, price: "1.00", quantity: 9 })));
    }
    if (pathname.endsWith("/stock")) return json([{ product_id: 5, name: "Laptop", sku: "A-100", price: "500.00", quantity: 9 }]);
    if (pathname === "/orders" && init.method === "POST") {
      posts.push({ key: headers["Idempotency-Key"], body: init.body as string, company });
      if (hold) await new Promise<void>((resolve) => (release = resolve));
      const answer = answers.shift() ?? "ok";
      if (answer === "lost") throw new TypeError("network error");
      if (answer === "no-stock") return json({ detail: "Not enough stock for product 5" }, 409);
      if (answer === "still-processing") return json({ detail: "still being processed" }, 409, { "Retry-After": "1" });
      if (answer === "expired") return json({ detail: "Invalid or missing token" }, 401);
      return json({ id: 42 }, 201);
    }
    return json({ status: "shipped", created_at: "2026-12-20T10:00:00", items: [], total_amount: "500.00" });
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function openForm() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={["/orders/new"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);
  await screen.findByRole("option", { name: /Laptop/ });
  await user.selectOptions(screen.getByLabelText("Product 1"), "5");
  return user;
}

const create = () => screen.getByRole("button", { name: /Create order/ });
const again = () => screen.findByRole("button", { name: /Send the same order again/ });
const quantity = () => screen.getByLabelText("Quantity 1") as HTMLInputElement;
const created = () => screen.findByRole("heading", { name: "Order #42" });

test("after a lost answer the form is locked and every retry repeats the same key and content", async () => {
  answers = ["lost", "lost"];
  const user = await openForm();

  await user.click(create());
  await again();
  expect(quantity().closest("fieldset")?.disabled).toBe(true);
  await user.click(await again());
  await user.click(await again());

  await created();
  expect(posts).toHaveLength(3);
  expect(new Set(posts.map((p) => p.key)).size).toBe(1);
  expect(new Set(posts.map((p) => p.body)).size).toBe(1);
});

test("a product beyond the first hundred is found by searching, and the lines already chosen stay", async () => {
  many = true;
  const user = await openForm();
  expect(screen.getByText(/first 100 products/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: /Add product/ }));

  await user.type(screen.getByLabelText("Find a product"), "rare{Enter}");
  await screen.findAllByRole("option", { name: /Rare part/ });
  expect(posts).toEqual([]); // Enter searches, it does not send the order
  expect((screen.getByLabelText("Product 1") as HTMLSelectElement).selectedOptions[0].textContent).toMatch(/Laptop/);
  await user.selectOptions(screen.getByLabelText("Product 2"), "900");
  await user.clear(screen.getByLabelText("Find a product"));
  await screen.findAllByRole("option", { name: /Item 7/ });
  await user.click(create());

  await created();
  expect(JSON.parse(posts[0].body).items).toEqual([{ product_id: 5, quantity: 1 }, { product_id: 900, quantity: 1 }]);
});

test("two clicks at once send one request", async () => {
  hold = true;
  await openForm();

  act(() => {
    create().click();
    create().click();
  });

  await vi.waitFor(() => expect(release).not.toBeNull());
  expect(posts).toHaveLength(1);
  expect((screen.getByRole("button", { name: "Sending…" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => release!());
});

test("a clear refusal unlocks the form, and the changed order gets a new key", async () => {
  answers = ["no-stock"];
  const user = await openForm();

  await user.click(create());
  await screen.findByText(/Not enough stock/);
  expect(quantity().closest("fieldset")?.disabled).toBe(false);
  await user.clear(quantity());
  await user.type(quantity(), "2");
  await user.click(create());

  await created();
  expect(posts[1].key).not.toBe(posts[0].key);
});

test("'still being processed' is not a refusal: same key again", async () => {
  answers = ["still-processing"];
  const user = await openForm();
  await user.click(create());
  await user.click(await again());
  await created();
  expect(posts[1].key).toBe(posts[0].key);
});

test("the unknown order survives leaving the screen, and the other company never gets it", async () => {
  answers = ["lost"];
  const user = await openForm();
  await user.click(create());
  await again();

  await user.click(screen.getByRole("button", { name: "Switch to quds" }));
  await screen.findByRole("button", { name: /Create order/ }); // Quds has a clean form
  await user.click(screen.getByRole("link", { name: "Stock" }));
  await user.click(screen.getByRole("button", { name: "Switch to noor" }));
  await user.click(await screen.findByRole("link", { name: "New order" }));
  await user.click(await again());

  await created();
  expect(posts.map((p) => p.company)).toEqual(["noor", "noor"]);
  expect(posts[1].key).toBe(posts[0].key);
});

test("a session that expires mid-order keeps the key for after signing in again", async () => {
  answers = ["lost", "expired"];
  const user = await openForm();
  await user.click(create());
  await user.click(await again());
  await screen.findByText("Your session ended. Sign in again.");

  await signIn(user);
  await user.click(await again());

  await created();
  expect(new Set(posts.map((p) => p.key)).size).toBe(1);
});
