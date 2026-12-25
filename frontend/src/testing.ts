import { screen } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";
import { vi } from "vitest";

type Handler = (url: string, init: RequestInit, account: string | null) => Response | Promise<Response>;

/** A fake API that keeps the session cookie as the real one does (ADR 0019): GET /me answers 401 until a sign-in has
 *  succeeded, POST /auth/logout removes it. `account` is the email signed in, as the server knows it from the cookie.
 *  signedIn: the cookie is already there when the page opens (a refresh). */
export function stubApi(handler: Handler, { signedIn = null as string | null } = {}) {
  let account = signedIn;
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const { pathname } = new URL(url);
    if (pathname === "/auth/logout") {
      account = null;
      return new Response(null, { status: 204 });
    }
    if (pathname === "/auth/logout-everywhere") {
      account = null;
      return new Response(null, { status: 204 });
    }
    if (pathname === "/me" && account === null) return new Response(JSON.stringify({ detail: "Invalid or missing token" }), { status: 401 });
    const response = await handler(url, init, account);
    if ((pathname === "/auth/login" || pathname === "/invitations/accept") && response.ok) {
      account = JSON.parse(init.body as string).email;
    }
    return response;
  });
}

export async function signIn(user: UserEvent, email = "admin@noor.example.com") {
  // findBy: the page first asks whose the cookie is (none here), then shows the login form.
  await user.type(await screen.findByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

/** What GET /dashboard answers when nothing is wrong and the checklist is not shown (an employee). */
export const QUIET_DASHBOARD = {
  needs_attention: { payment_review: 0, shipping_review: 0, payment_conflict: 0, open_conflicts: 0 },
  low_stock: { below: 10, count: 0 },
  get_started: null,
};
