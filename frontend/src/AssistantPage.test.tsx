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
const RUG = { sku: "R-1", name: "Rug", on_hand: 90, sold_per_day: 0.1, days_left: 900, runs_out_on: null };
let sells: unknown[];
let canAsk: boolean;
let needsCode: boolean;
let reply: () => Response;
let asked: unknown[];

beforeEach(() => {
  sells = [CHAIR, RUG];
  canAsk = true;
  needsCode = false;
  asked = [];
  reply = () => json({ answer: "Chairs last <b>five</b> days.", used: [{ tool: "products_running_out", rows: [CHAIR] }] });
  stubApi(async (url: string, init: RequestInit) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem", email: "a@noor.example.com", role: "employee", organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/assistant/forecast") return json({ items: sells, can_ask: canAsk, needs_code: needsCode });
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

const say = async (user: ReturnType<typeof userEvent.setup>, text: string) => {
  await user.type(await screen.findByLabelText("Message"), text);
  await user.click(screen.getByRole("button", { name: "Send" }));
};

test("the answer is plain text in the conversation, with the numbers it was given", async () => {
  const user = await open();
  await say(user, "What runs out?");
  const chat = screen.getByRole("log", { name: "Conversation" });
  expect(await within(chat).findByText("Chairs last <b>five</b> days.")).toBeTruthy(); // not HTML
  expect(within(chat).getByText("What runs out?")).toBeTruthy();
  expect(within(within(chat).getByRole("table", { name: "Products running out", hidden: true })).getByText("C-1")).toBeTruthy();
  expect(screen.getByText(/do not type private information/)).toBeTruthy();
  expect(screen.queryByLabelText("Access code")).toBeNull();
});

test("a second message carries what was said before, and a new chat forgets it", async () => {
  const user = await open();
  await say(user, "What runs out?");
  await screen.findByText(/Chairs last/);
  await user.type(screen.getByLabelText("Message"), "And then?{Enter}");
  await vi.waitFor(() => expect(asked).toHaveLength(2));
  expect(asked).toEqual([
    { question: "What runs out?", code: "", history: [] },
    { question: "And then?", code: "", history: [{ role: "user", content: "What runs out?" }, { role: "assistant", content: "Chairs last <b>five</b> days." }] },
  ]);
  await vi.waitFor(() => expect(screen.getAllByText(/Chairs last/)).toHaveLength(2));
  await user.click(screen.getByRole("button", { name: "New chat" }));
  expect(screen.queryByText("What runs out?")).toBeNull();
});

test("an idea is sent with one click", async () => {
  const user = await open();
  await user.click(await screen.findByRole("button", { name: "Which products may run out next week?" }));
  await screen.findByText(/Chairs last/);
  expect(asked).toHaveLength(1);
});

test("without a model the forecast is still there", async () => {
  canAsk = false;
  await open();
  expect(within(await screen.findByRole("table", { name: "Forecast" })).getByText("Chair")).toBeTruthy();
  expect(screen.getByText(/not set up here/)).toBeTruthy();
  expect(screen.queryByLabelText("Message")).toBeNull();
  const [, chair, rug] = within(screen.getByRole("table", { name: "Forecast" })).getAllByRole("row");
  expect(chair!.textContent).toContain("Order now");
  expect(rug!.textContent).toContain("In more than a year");
  expect(rug!.textContent).toContain("Enough");
});

test("before the first sale the forecast says why it is empty", async () => {
  sells = [];
  await open();
  expect(await screen.findByText("Nothing sold in the last four weeks")).toBeTruthy();
});

test("an access code is asked for where one is needed", async () => {
  needsCode = true;
  const user = await open();
  await user.type(await screen.findByLabelText("Access code"), "olive");
  expect(document.querySelector("input[type=password]")).toBeNull(); // or the browser fills the form like a login
  await say(user, "What runs out?");
  await screen.findByText(/Chairs last/);
  expect(asked).toEqual([{ question: "What runs out?", code: "olive", history: [] }]);
});

test("a message that fails says why and goes back to the box, to be sent again", async () => {
  reply = () => json({ detail: "The assistant did not answer. Try again." }, 503);
  const user = await open();
  await say(user, "What runs out?");
  expect(await screen.findByText(/did not answer/)).toBeTruthy();
  expect((screen.getByLabelText("Message") as HTMLInputElement).value).toBe("What runs out?");
  expect(screen.getByRole("table", { name: "Forecast" })).toBeTruthy();
});
