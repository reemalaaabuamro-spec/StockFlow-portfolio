import { Building2, Mail } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { AuthLayout, Field, NEW_PASSWORD, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { ErrorMessage } from "./ErrorMessage";
import { useSession } from "./session";

export function RegisterPage() {
  const { authenticate, busy } = useSession();
  const [organization, setOrganization] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await authenticate("/auth/register", { organization_name: organization, email, password });
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  return (
    <AuthLayout title="Create your company" description="You become its admin and can invite your team.">
      <ErrorMessage error={error ? { message: error } : null} />
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field id="organization" label="Company name" icon={Building2} autoComplete="organization" maxLength={200}
          value={organization} onChange={setOrganization} />
        <Field id="email" label="Email" icon={Mail} type="email" autoComplete="username" placeholder="you@company.com"
          value={email} onChange={setEmail} />
        <PasswordField {...NEW_PASSWORD} value={password} onChange={setPassword} />
        <SubmitButton busy={busy} label="Create company" busyLabel="Creating…" />
      </form>
      <p className="mt-6 text-center text-muted-foreground">
        Already have an account?{" "}
        <Link to="/" className="font-semibold text-primary hover:underline">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
