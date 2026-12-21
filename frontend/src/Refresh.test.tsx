import { QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { App } from "./App";
import { createQueryClient } from "./queryClient";
import { SessionProvider } from "./session";
import { QUIET_DASHBOARD, stubApi } from "./testing";

const json = (body: unknown) => new Response(JSON.stringify(body));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function open(signedIn: string | null) {
  stubApi(
    async (url) => {
      const { pathname } = new URL(url);
      if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "admin@noor.example.com", role: "admin", organization: { id: 1, name: "Noor" } });
      if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
      return json({ items: [], next_cursor: null });
    },
    { signedIn },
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
}

test("a refresh with the cookie goes straight back to the page, without showing the login form", async () => {
  open("admin@noor.example.com");
  // The first screen, before /me has answered: not the login form, which would only flash.
  expect(screen.getByText("Loading…")).toBeTruthy();
  expect(screen.queryByLabelText("Email")).toBeNull();

  await screen.findByRole("heading", { name: "Orders" });
  expect(screen.queryByLabelText("Email")).toBeNull();
});

test("a refresh without the cookie shows the login form once the API has said so", async () => {
  open(null);
  expect(screen.queryByLabelText("Email")).toBeNull();
  await screen.findByLabelText("Email");
});
