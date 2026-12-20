import { Mail } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { AuthLayout, Field, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { ErrorMessage } from "./ErrorMessage";
import { useSession } from "./session";

export function LoginPage() {
  const { login, busy, notice } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await login(email, password);
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  return (
    <AuthLayout title="Welcome back" description="Sign in to your company.">
      {notice && <p className="mb-4 rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">{notice}</p>}
      <ErrorMessage error={error ? { message: error } : null} />
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field id="email" label="Email" icon={Mail} type="email" autoComplete="username" placeholder="you@company.com"
          value={email} onChange={setEmail} />
        <PasswordField autoComplete="current-password" placeholder="Your password" value={password} onChange={setPassword} />
        <SubmitButton busy={busy} label="Sign in" busyLabel="Signing in…" />
      </form>
      <p className="mt-6 text-center text-muted-foreground">
        Don't have an account?{" "}
        <Link to="/register" className="font-semibold text-primary hover:underline">Create your company</Link>
      </p>
    </AuthLayout>
  );
}
