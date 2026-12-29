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
const CHAIR = { sku: "C-1", name: "Chair", on_hand: 10, sold_per_day: 2, days_left: 5, runs_out_on: "2026-12-30" };
let canAsk: boolean;
let needsCode: boolean;
let reply: () => Response;
let asked: unknown[];

beforeEach(() => {
  canAsk = true;
  needsCode = false;
  asked = [];
  reply = () => json({ answer: "Chairs last <b>five</b> days.", used: [{ tool: "products_running_out", rows: [CHAIR] }] });
  stubApi(async (url: string, init: RequestInit) => {
    const { pathname, searchParams } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem", email: "a@noor.example.com", role: "employee", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/assistant/forecast") return json({ items: searchParams.get("within_days") === "7" ? [CHAIR] : [], can_ask: canAsk, needs_code: needsCode });
    if (pathname === "/assistant/questions") {
      asked.push(JSON.parse(init.body as string));
      return reply();
    }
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
        <MemoryRouter initialEntries={["/assistant"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);
  return user;
}

test("the answer is plain text, marked as AI, next to the numbers it was given", async () => {
  const user = await open();
  await user.type(await screen.findByLabelText("Ask about stock and sales"), "What runs out?");
  expect(screen.getByText(/Do not type private information/)).toBeTruthy();
  await user.click(screen.getByRole("button", { name: "Ask" }));
  const answer = await screen.findByRole("region", { name: "Answer" });
  expect(within(answer).getByText("Chairs last <b>five</b> days.")).toBeTruthy(); // not HTML
  expect(within(answer).getByText(/Written by AI/)).toBeTruthy();
  expect(within(within(answer).getByRole("table", { name: "Products running out" })).getByText("C-1")).toBeTruthy();
  expect(asked).toEqual([{ question: "What runs out?", code: "" }]);
  expect(screen.queryByLabelText("Access code")).toBeNull();
});

test("without a model the forecast is still there", async () => {
  canAsk = false;
  const user = await open();
  expect(within(await screen.findByRole("table", { name: "Forecast" })).getByText("Chair")).toBeTruthy();
  expect(screen.getByText(/not set up here/)).toBeTruthy();
  expect(screen.queryByLabelText("Ask about stock and sales")).toBeNull();
  await user.selectOptions(screen.getByLabelText("Runs out within"), "30");
  expect(await screen.findByText("Nothing runs out in this time")).toBeTruthy();
});

test("an access code is asked for where one is needed", async () => {
  needsCode = true;
  const user = await open();
  await user.type(await screen.findByLabelText("Ask about stock and sales"), "What runs out?");
  expect(document.querySelector("input[type=password]")).toBeNull(); // or the browser fills the form like a login
  await user.type(screen.getByLabelText("Access code"), "olive");
  await user.click(screen.getByRole("button", { name: "Ask" }));
  await screen.findByRole("region", { name: "Answer" });
  expect(asked).toEqual([{ question: "What runs out?", code: "olive" }]);
});

test("a question that fails says why and leaves the forecast", async () => {
  reply = () => json({ detail: "The assistant did not answer. Try again." }, 503);
  const user = await open();
  await user.type(await screen.findByLabelText("Ask about stock and sales"), "What runs out?");
  await user.click(screen.getByRole("button", { name: "Ask" }));
  expect(await screen.findByText(/did not answer/)).toBeTruthy();
  expect(screen.getByRole("table", { name: "Forecast" })).toBeTruthy();
});
