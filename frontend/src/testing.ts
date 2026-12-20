import { screen } from "@testing-library/react";
import type { UserEvent } from "@testing-library/user-event";

export async function signIn(user: UserEvent, email = "admin@noor.example.com") {
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), "test-pass-123");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}
