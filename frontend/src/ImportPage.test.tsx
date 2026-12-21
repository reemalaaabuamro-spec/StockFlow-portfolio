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
const job = (status: string, done: number) => ({
  id: 4, filename: "p.csv", status, progress_percent: done * 50, rows_done: done, total_rows: 2,
  created: done ? 1 : 0, updated: 0, unchanged: 0, rejected: done === 2 ? 1 : 0, error_message: null,
});

let role: string;
let uploaded: FormData | null;
let polls: number;
let downloads: { expectedUser: string; credentials: RequestCredentials | undefined }[];

beforeEach(() => {
  role = "manager";
  uploaded = null;
  polls = 0;
  downloads = [];
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
  stubApi(async (url: string, init: RequestInit, account) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/login") return json({ access_token: "t" });
    if (pathname === "/me") return json({ id: 1, name: "Reem Abu Amro", email: "m@noor.example.com", role, organization: { id: 1, name: "Noor" } });
    if (pathname === "/dashboard") return json(QUIET_DASHBOARD);
    if (pathname === "/imports") {
      uploaded = init.body as FormData;
      return json(job("queued", 0), 202);
    }
    if (pathname === "/imports/4") return json(++polls === 1 ? job("running", 1) : job("completed", 2));
    if (pathname === "/imports/4/errors") return json([{ line_number: 3, sku: "B", name: "Broken", price: "abc", reason: "price is not a number" }]);
    if (pathname === "/imports/4/errors.csv") {
      downloads.push({ expectedUser: (init.headers as Record<string, string>)["X-Expected-User"], credentials: init.credentials });
      return new Response("sku,name,price\n");
    }
    return json({ items: [], next_cursor: null });
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function openPage() {
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SessionProvider>
        <MemoryRouter initialEntries={["/import"]}>
          <App />
        </MemoryRouter>
      </SessionProvider>
    </QueryClientProvider>,
  );
  await signIn(user);
  return user;
}

test("uploads the file, follows the progress and downloads the rejected rows with the cookie", async () => {
  const user = await openPage();
  const file = new File(["sku,name,price\n"], "p.csv", { type: "text/csv" });
  await user.upload(screen.getByLabelText(/CSV file/), file);
  await user.click(screen.getByRole("button", { name: /Upload/ }));

  await screen.findByText(/100% · 2 of 2 rows/, {}, { timeout: 4000 });
  await screen.findByText("price is not a number");
  expect((uploaded!.get("file") as File).name).toBe("p.csv");
  await user.click(screen.getByRole("button", { name: /Download rejected rows/ }));
  await vi.waitFor(() => expect(downloads).toEqual([{ expectedUser: "1", credentials: "include" }]));
}, 10000);

test("an employee gets no upload form", async () => {
  role = "employee";
  await openPage();
  await screen.findByText("Uploading is for admins and managers.");
  expect(screen.queryByLabelText(/CSV file/)).toBeNull();
  expect(screen.queryByRole("link", { name: "Import CSV" })).toBeNull();
});

const csv = (text: string, name = "p.csv") => new File([text], name, { type: "text/csv" });
const uploadButton = () => screen.getByRole("button", { name: /Upload/ }) as HTMLButtonElement;

test("a chosen file shows its name and size, with a way to remove it", async () => {
  const user = await openPage();
  await user.upload(await screen.findByLabelText(/CSV file/), csv("sku,name,price\nA,Laptop,5\n"));

  expect(screen.getByText("p.csv")).toBeTruthy();
  expect(screen.getByText("26 B")).toBeTruthy(); // 15 + 11 bytes
  expect(screen.getByRole("button", { name: "Remove p.csv" })).toBeTruthy();
  await vi.waitFor(() => expect(uploadButton().disabled).toBe(false));
});

test("Remove empties the choice and disables Upload, and nothing is sent", async () => {
  const user = await openPage();
  const field = (await screen.findByLabelText(/CSV file/)) as HTMLInputElement;
  await user.upload(field, csv("sku,name,price\n"));
  await user.click(screen.getByRole("button", { name: "Remove p.csv" }));

  expect(screen.queryByText("p.csv")).toBeNull();
  expect(field.value).toBe(""); // the input itself is empty too
  expect(uploadButton().disabled).toBe(true);
  await user.click(uploadButton());
  expect(uploaded).toBeNull();
});

test("the same file can be chosen again after Remove, and then uploaded", async () => {
  const user = await openPage();
  const field = (await screen.findByLabelText(/CSV file/)) as HTMLInputElement;
  const file = csv("sku,name,price\n");
  await user.upload(field, file);
  await user.click(screen.getByRole("button", { name: "Remove p.csv" }));
  await user.upload(field, file); // a browser fires no change for the file the input already holds

  await screen.findByText("p.csv");
  await vi.waitFor(() => expect(uploadButton().disabled).toBe(false));
  await user.click(uploadButton());
  await vi.waitFor(() => expect((uploaded?.get("file") as File | undefined)?.name).toBe("p.csv"));
});

test("a file without the columns sku, name, price is named in a warning and not uploaded", async () => {
  const user = await openPage();
  await user.upload(await screen.findByLabelText(/CSV file/), csv("SKU;Name;Price\nA;Laptop;5\n", "excel.csv"));

  const warning = await screen.findByRole("alert");
  expect(warning.textContent).toContain("no column sku, name, price");
  expect(uploadButton().disabled).toBe(true);
  await user.click(uploadButton());
  expect(uploaded).toBeNull();

  // Removing it takes the warning away too.
  await user.click(screen.getByRole("button", { name: "Remove excel.csv" }));
  expect(screen.queryByRole("alert")).toBeNull();
});

test("Upload waits until the first line has been read", async () => {
  const user = await openPage();
  let release!: () => void;
  const real = Blob.prototype.text;
  // A slow disk: reading the start of the file takes as long as the test says.
  vi.spyOn(Blob.prototype, "text").mockImplementation(function (this: Blob) {
    return new Promise<string>((resolve) => (release = () => resolve(real.call(this))));
  });
  await user.upload(await screen.findByLabelText(/CSV file/), csv("sku,name,price\n"));

  await screen.findByText("p.csv");
  expect(uploadButton().disabled).toBe(true);
  await user.click(uploadButton());
  expect(uploaded).toBeNull();
  release();
  await vi.waitFor(() => expect(uploadButton().disabled).toBe(false));
});
