import { screen } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";

export async function signIn(user: UserEvent, email = "admin@noor.example.com") {
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

/** What GET /dashboard answers when nothing is wrong and the checklist is not shown (an employee). */
export const QUIET_DASHBOARD = {
  needs_attention: { payment_review: 0, shipping_review: 0, payment_conflict: 0, open_conflicts: 0 },
  low_stock: { below: 10, count: 0 },
  get_started: null,
};
