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
const ACME = { id: 7, name: "Acme Parts", email: "orders@acme.example.com", phone: null };
const OLD = { id: 8, name: "Old Supplier", deleted: true };

let role: string;
let products: Record<string, unknown>[];
let suppliers: (typeof ACME)[];
let sent: { method: string; path: string; body: unknown }[];
let refuse: { status: number; detail: string } | null;
let asked: string[]; // every GET /products, as the browser sent it

beforeEach(() => {
  role = "admin";
  refuse = null;
  sent = [];
  asked = [];
  suppliers = [ACME];
  products = [
    { id: 1, sku: "OLD-1", name: "Hammer", price: "9.00", supplier: OLD },
    { id: 2, sku: "PLN-1", name: "Plane", price: "20.00", supplier: null },
  ];
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname } = new URL(url);
    const method = init.method ?? "GET";
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "x@noor.example.com", role, organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (method !== "GET") {
      sent.push({ method, path: pathname, body });
      if (refuse) return json({ detail: refuse.detail }, refuse.status);
      if (pathname === "/suppliers") suppliers = [...suppliers, { ...body, id: 9 }];
      if (pathname === "/products") products = [...products, { id: 3, ...body, supplier: null }];
      return method === "DELETE" ? new Response(null, { status: 204 }) : json({});
    }
    if (pathname === "/products") {
      const q = new URL(url).searchParams.get("q");
      asked.push(q ?? "(none)");
      return json(q ? products.filter((p) => String(p.name).toLowerCase().includes(q.toLowerCase())) : products);
    }
    if (pathname === "/suppliers") return json(suppliers);
    return json([]);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function open(path: string) {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);
  return user;
}

test("a new product is sent with the chosen supplier and appears in the list", async () => {
  const user = await open("/products");
  await user.click(await screen.findByRole("button", { name: "Add product" }));
  await user.type(screen.getByLabelText("SKU"), "NL-1");
  await user.type(screen.getByLabelText("Name"), "Nail");
  await user.type(screen.getByLabelText("Price"), "0.50");
  await user.selectOptions(await screen.findByRole("option", { name: "Acme Parts" }).then(() => screen.getByLabelText(/Supplier/)), "Acme Parts");
  await user.click(screen.getByRole("button", { name: "Save product" }));

  await screen.findByText("Nail");
  expect(sent).toEqual([{ method: "POST", path: "/products", body: { sku: "NL-1", name: "Nail", price: "0.50", supplier_id: 7 } }]);
  expect(screen.queryByRole("button", { name: "Save product" })).toBeNull(); // the form closed
});

test("a product whose supplier was deleted shows it, and can be saved with it unchanged", async () => {
  const user = await open("/products");
  const row = (await screen.findByText("Hammer")).closest("tr")!;
  expect(within(row).getByText(/Old Supplier/).textContent).toContain("(deleted)");

  await user.click(within(row).getByRole("button", { name: "Edit Hammer" }));
  const select = screen.getByLabelText(/Supplier/) as HTMLSelectElement;
  expect(select.selectedOptions[0].textContent).toBe("Old Supplier (deleted)");
  await user.clear(screen.getByLabelText("Price"));
  await user.type(screen.getByLabelText("Price"), "9.50");
  await user.click(screen.getByRole("button", { name: "Save product" }));

  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual({ method: "PUT", path: "/products/1", body: { sku: "OLD-1", name: "Hammer", price: "9.50", supplier_id: 8 } });
});

test("choosing no supplier sends null, because PUT replaces the whole product", async () => {
  const user = await open("/products");
  await user.click(await screen.findByRole("button", { name: "Edit Hammer" }));
  await user.selectOptions(screen.getByLabelText(/Supplier/), "No supplier");
  await user.click(screen.getByRole("button", { name: "Save product" }));

  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect((sent[0].body as { supplier_id: unknown }).supplier_id).toBeNull();
});

test("the server's refusal is shown and the form stays open", async () => {
  refuse = { status: 409, detail: "SKU already exists" };
  const user = await open("/products");
  await user.click(await screen.findByRole("button", { name: "Edit Plane" }));
  await user.click(screen.getByRole("button", { name: "Save product" }));

  await screen.findByText(/SKU already exists/);
  expect(screen.getByRole("button", { name: "Save product" })).toBeTruthy();
});

test("deleting needs a second click, and the first sends nothing", async () => {
  const user = await open("/products");
  await user.click(await screen.findByRole("button", { name: "Delete Plane" }));
  expect(sent).toEqual([]);

  await user.click(screen.getByRole("button", { name: "Confirm delete Plane" }));
  await vi.waitFor(() => expect(sent).toEqual([{ method: "DELETE", path: "/products/2", body: undefined }]));
});

test("an employee is offered no way to change anything (the server refuses it anyway)", async () => {
  role = "employee";
  await open("/products");
  await screen.findByText("Hammer");
  for (const name of [/Add product/, /Edit/, /Delete/]) expect(screen.queryByRole("button", { name })).toBeNull();
});

test("a supplier needs only a name; empty email and phone are sent as null", async () => {
  const user = await open("/suppliers");
  await screen.findByText("Acme Parts");
  await user.click(screen.getByRole("button", { name: "Add supplier" }));
  await user.type(screen.getByLabelText("Name"), "Zed Ltd");
  await user.click(screen.getByRole("button", { name: "Save supplier" }));

  await screen.findByText("Zed Ltd");
  expect(sent).toEqual([{ method: "POST", path: "/suppliers", body: { name: "Zed Ltd", email: null, phone: null } }]);
});

test("searching sends one request when the typing stops, and the list is what the server found", async () => {
  const user = await open("/products");
  await screen.findByText("Hammer");

  await user.type(screen.getByLabelText("Search products"), "plan");

  await vi.waitFor(() => expect(screen.queryByText("Hammer")).toBeNull()); // Plane was there before, Hammer goes
  await screen.findByText("Plane"); // the list may be empty for a moment while the answer comes
  expect(asked).toEqual(["(none)", "plan"]); // not "p", "pl", "pla"
});

test("clearing the search shows everything again, and no match says so", async () => {
  const user = await open("/products?q=zzz");
  await screen.findByText('No product matches "zzz"');

  await user.clear(screen.getByLabelText("Search products"));

  await screen.findByText("Hammer");
  expect(asked.at(-1)).toBe("(none)");
});
