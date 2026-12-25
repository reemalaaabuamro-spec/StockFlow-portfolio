import { Mail } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { request } from "@/api";
import { AuthLayout, Field, SubmitButton } from "@/components/AuthLayout";
import { DemoNote } from "@/components/DemoNote";
import { ErrorMessage } from "./ErrorMessage";

/** Asks for a link to choose a new password. The answer is the same for every address, and is shown as it is. */
export function ForgotPage() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setAnswer(null);
    setError(null);
    try {
      setAnswer((await request<{ detail: string }>("/auth/forgot-password", { method: "POST", body: { email } })).detail);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthLayout title="Forgot your password?" description="We email you a link to choose a new one.">
      <ErrorMessage error={error ? { message: error } : null} />
      {answer && <p role="status" className="mb-4 rounded-xl bg-muted px-4 py-3">{answer}</p>}
      <DemoNote>This is a public demo and sends no email. Use a demo account, or create a new company.</DemoNote>
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field id="email" label="Email" icon={Mail} type="email" autoComplete="username" placeholder="you@company.com"
          value={email} onChange={setEmail} />
        <SubmitButton busy={busy} label="Send the link" busyLabel="Sending…" />
      </form>
      <p className="mt-6 text-center text-muted-foreground">
        <Link to="/" className="font-semibold text-primary hover:underline">Back to sign in</Link>
      </p>
    </AuthLayout>
  );
}
