import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, stubApi } from "./testing";

/** One person in several companies (ADR 0024). */

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

let companies: { id: number; name: string; role: string }[];
let present: number;
let refuse: boolean;
let sent: { path: string; body: unknown; company: string | undefined }[];

beforeEach(() => {
  companies = [{ id: 1, name: "Noor", role: "admin" }, { id: 2, name: "Quds", role: "employee" }];
  present = 1;
  refuse = false;
  sent = [];
  stubApi(
    async (url, init) => {
      const { pathname } = new URL(url);
      const company = (init.headers as Record<string, string>)["X-Expected-Company"];
      const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
      if (init.method === "POST") sent.push({ path: pathname, body, company });
      if (pathname === "/me") {
        const { id, name, role } = companies.find((c) => c.id === present)!;
        return json({ id: 5, name: "Omar", email: "omar@x.example.com", role, organization: { id, name }, companies });
      }
      if (company !== String(present)) return json({ detail: "This browser is now signed in as another account" }, 409);
      if (pathname === "/auth/switch") {
        if (refuse) return json({ detail: "Company not found" }, 404);
        present = body.company_id;
        return json({ token_type: "cookie" });
      }
      if (pathname === "/companies") {
        companies = [...companies, { id: 3, name: body.name, role: "admin" }];
        return json(companies[2], 201);
      }
      if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
      return json({ items: [], next_cursor: null });
    },
    { signedIn: "omar@x.example.com" },
  );
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={["/orders"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const open = async (user: ReturnType<typeof userEvent.setup>) => user.click(await screen.findByText("Companies"));

test("switching shows the other company with the role there", async () => {
  const user = userEvent.setup();
  await open(user);
  await user.click(screen.getByRole("button", { name: /Quds/ }));
  await screen.findByText("employee", { selector: "header p span" });
  expect(screen.queryByRole("link", { name: "Team" })).toBeNull();
  expect(sent).toEqual([{ path: "/auth/switch", body: { company_id: 2 }, company: "1" }]);
});

test("a refused switch leaves one where one was", async () => {
  refuse = true;
  const user = userEvent.setup();
  await open(user);
  await user.click(screen.getByRole("button", { name: /Quds/ }));
  await screen.findByText("admin", { selector: "header p span" });
  expect(screen.getByRole("heading", { name: "Orders" })).toBeTruthy();
});

test("a new company is made and entered", async () => {
  const user = userEvent.setup();
  await open(user);
  await user.type(screen.getByLabelText("New company name"), "Third");
  await user.click(screen.getByRole("button", { name: "Create company" }));
  await vi.waitFor(() => expect(present).toBe(3));
  expect(sent.map((r) => r.path)).toEqual(["/companies", "/auth/switch"]);
});

test("a tab follows when another tab switched the company", async () => {
  const user = userEvent.setup();
  await open(user);
  present = 2; // the other tab
  await user.click(screen.getByRole("button", { name: "Refresh" }));
  await screen.findByText(/signed in as omar@x.example.com \(Quds\) in another tab/);
});

test("log out everywhere leads to the login page", async () => {
  const user = userEvent.setup();
  await open(user);
  await user.click(screen.getByRole("button", { name: "Log out everywhere" }));
  await screen.findByText("You are logged out on every device.");
});
