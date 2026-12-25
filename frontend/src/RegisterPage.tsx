import { Building2, Mail, User } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { request } from "@/api";
import { AuthLayout, Field, NEW_PASSWORD, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { DemoNote } from "@/components/DemoNote";
import { ResendEmail } from "@/components/ResendEmail";
import { ErrorMessage } from "./ErrorMessage";

export function RegisterPage() {
  const navigate = useNavigate();
  const [organization, setOrganization] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    setPending(true);
    try {
      // No token comes back: the account exists, but it cannot sign in before the address is confirmed.
      // Except in the public demo, which has no mail server: there it can sign in already.
      const { confirmed } = await request<{ confirmed: boolean }>("/auth/register", {
        method: "POST",
        body: { organization_name: organization, name, email, password },
      });
      if (confirmed) navigate("/", { state: { notice: "Your company is ready. Sign in.", email } });
      else setSentTo(email);
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setPending(false);
    }
  }

  if (sentTo !== null) {
    return (
      <AuthLayout title="Check your email" description={`We sent a link to ${sentTo}. Open it to confirm the address; it works once, for 24 hours.`}>
        <ResendEmail email={sentTo} />
        <p className="mt-6 text-center text-muted-foreground">
          Confirmed it? <Link to="/" className="font-semibold text-primary hover:underline">Sign in</Link>
        </p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Create your company" description="You become its admin and can invite your team.">
      <ErrorMessage error={error ? { message: error } : null} />
      <DemoNote>
        This is a public demo. No email is sent, and your company is erased when the demo restarts, often after 15 quiet
        minutes. Use a made-up email and a password you use nowhere else.
      </DemoNote>
      <form onSubmit={submit} className="flex flex-col gap-5">
        <Field id="organization" label="Company name" icon={Building2} autoComplete="organization" maxLength={200}
          value={organization} onChange={setOrganization} />
        <Field id="name" label="Your name" icon={User} autoComplete="name" maxLength={100} value={name} onChange={setName} />
        <Field id="email" label="Email" icon={Mail} type="email" autoComplete="username" placeholder="you@company.com"
          value={email} onChange={setEmail} />
        <PasswordField {...NEW_PASSWORD} value={password} onChange={setPassword} />
        <SubmitButton busy={pending} label="Create company" busyLabel="Creating…" />
      </form>
      <p className="mt-6 text-center text-muted-foreground">
        Already have an account?{" "}
        <Link to="/" className="font-semibold text-primary hover:underline">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
