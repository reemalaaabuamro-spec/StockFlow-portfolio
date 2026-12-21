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
const WAREHOUSES: Record<string, { id: number; name: string }[]> = {
  noor: [{ id: 1, name: "Noor main" }, { id: 3, name: "Noor spare" }],
  quds: [{ id: 2, name: "Quds main" }],
};
const row = (id: number, name: string, quantity: number) => ({ product_id: id, sku: `S-${id}`, name, price: "1.00", quantity });
const STOCK: Record<number, ReturnType<typeof row>[]> = {
  1: [row(1, "Noor laptop", 7)],
  2: [row(2, "Quds chair", 4)],
  3: [row(1, "Noor laptop", 0)],
};

beforeEach(() => {
  // The token is the company name; like the real API, another company's warehouse is "not found".
  stubApi(async (url: string, init: RequestInit, account) => {
    const path = new URL(url).pathname;
    if (path === "/auth/login") {
      return json({ access_token: JSON.parse(init.body as string).email.split("@")[1].split(".")[0] });
    }
    const company = account!.split("@")[1].split(".")[0]; // whose the cookie is
    if (path === "/me") {
      return json({ id: company === "noor" ? 1 : 2, name: "Reem Abu Amro", email: `admin@${company}.example.com`, role: "admin", organization: { id: company === "noor" ? 1 : 2, name: company } });
    }
    if (path === "/dashboard") return json(QUIET_DASHBOARD);
    if (path === "/warehouses") return json(WAREHOUSES[company]);
    const id = Number(path.split("/")[2]);
    if (!WAREHOUSES[company].some((w) => w.id === id)) return json({ detail: "Warehouse not found" }, 404);
    return json(STOCK[id]);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function signInAsNoor() {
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
  await screen.findByText("Noor laptop");
  return user;
}

const quantity = () => screen.getByRole("row", { name: /Noor laptop/ }).children[3]?.textContent; // SKU, product, price, quantity, History

test("shows the stock of the chosen warehouse, zero included", async () => {
  const user = await signInAsNoor();
  expect(quantity()).toBe("7");

  await user.selectOptions(screen.getByLabelText("Warehouse"), "Noor spare");

  await vi.waitFor(() => expect(quantity()).toBe("0"));
});

test("after switching, the other company's warehouse is not found and nothing of it stays", async () => {
  const user = await signInAsNoor();
  await user.selectOptions(screen.getByLabelText("Warehouse"), "Noor spare");

  await user.click(screen.getByRole("button", { name: "Switch to quds" }));

  expect((await screen.findByRole("alert")).textContent).toBe("Not found. Warehouse not found");
  expect(document.body.textContent).not.toContain("Noor");

  await user.selectOptions(screen.getByLabelText("Warehouse"), "Quds main");
  await screen.findByText("Quds chair");
});

test("the eye button shows and hides the password", async () => {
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
  const field = (await screen.findByLabelText("Password")) as HTMLInputElement;
  expect(field.type).toBe("password");
  await user.click(screen.getByRole("button", { name: "Show password" }));
  expect(field.type).toBe("text");
  await user.click(screen.getByRole("button", { name: "Hide password" }));
  expect(field.type).toBe("password");
});

test("the login page names no demo account", () => {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  expect(document.body.textContent).not.toMatch(/demo|noor|quds/i);
});
