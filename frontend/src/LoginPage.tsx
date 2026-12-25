import { Mail } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router";
import { ApiError } from "@/api";
import { AuthLayout, Field, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { DemoNote } from "@/components/DemoNote";
import { ResendEmail } from "@/components/ResendEmail";
import { ErrorMessage } from "./ErrorMessage";
import { useSession } from "./session";

export function LoginPage() {
  const { login, busy, notice } = useSession();
  // "Email confirmed" and the like arrive from another page as the state of the navigation, and from registering the email.
  const arrived = useLocation().state as { notice?: string; email?: string } | null;
  const [email, setEmail] = useState(arrived?.email ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unconfirmed, setUnconfirmed] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setUnconfirmed(false);
    try {
      await login(email, password);
    } catch (failure) {
      // The server says "not confirmed" only after the password was right.
      if (failure instanceof ApiError && failure.status === 403) {
        setUnconfirmed(true);
        setError("Your email address is not confirmed yet. Open the link we sent you, or ask for a new one.");
      } else {
        setError((failure as Error).message);
      }
    }
  }

  return (
    <AuthLayout title="Welcome back" description="Sign in to your company.">
      {(notice ?? arrived?.notice) && <p className="mb-4 rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">{notice ?? arrived?.notice}</p>}
      <ErrorMessage error={error ? { message: error } : null} />
      {unconfirmed && <div className="mb-5"><ResendEmail email={email} /></div>}
      <DemoNote>
        This is a public demo. Sign in as <strong>admin@noor.example.com</strong> with <strong>demo-pass-123</strong>.
      </DemoNote>
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field id="email" label="Email" icon={Mail} type="email" autoComplete="username" placeholder="you@company.com"
          value={email} onChange={setEmail} />
        <PasswordField autoComplete="current-password" placeholder="Your password" value={password} onChange={setPassword} />
        <Link to="/forgot" className="self-end text-sm font-semibold text-primary hover:underline">Forgot your password?</Link>
        <SubmitButton busy={busy} label="Sign in" busyLabel="Signing in…" />
      </form>
      <p className="mt-6 text-center text-muted-foreground">
        Don't have an account?{" "}
        <Link to="/register" className="font-semibold text-primary hover:underline">Create your company</Link>
      </p>
    </AuthLayout>
  );
}
