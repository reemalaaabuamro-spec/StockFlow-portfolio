import { Mail, User } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { AuthLayout, Field, NEW_PASSWORD, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { ErrorMessage } from "./ErrorMessage";
import { useSession } from "./session";

/** Where an invitation link lands: /join#code=... The part after # is never sent to any server,
 *  so the code stays out of access logs, and we take it out of the address bar at once. */
export function JoinPage() {
  const { authenticate, busy } = useSession();
  const { hash } = useLocation();
  const navigate = useNavigate();
  const [code] = useState(() => new URLSearchParams(hash.slice(1)).get("code"));
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (hash) navigate("/join", { replace: true });
  }, [hash, navigate]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      await authenticate("/invitations/accept", { code, name, email, password });
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  return (
    <AuthLayout title="Join your company" description="Use the email address the invitation was made for. If it already has an account, enter the password of that account.">
      <ErrorMessage error={error ? { message: error } : null} />
      {code ? (
        <form onSubmit={submit} className="flex flex-col gap-5">
          <Field id="name" label="Your name" icon={User} autoComplete="name" maxLength={100} value={name} onChange={setName} />
          <Field id="email" label="Email" icon={Mail} type="email" autoComplete="username" placeholder="you@company.com"
            value={email} onChange={setEmail} />
          <PasswordField {...NEW_PASSWORD} value={password} onChange={setPassword} />
          <SubmitButton busy={busy} label="Join" busyLabel="Joining…" />
        </form>
      ) : (
        <p className="rounded-xl bg-muted px-4 py-3">This link has no invitation code. Open the whole link again, or ask your admin for a new one.</p>
      )}
      <p className="mt-6 text-center text-muted-foreground">
        Already have an account?{" "}
        <Link to="/" className="font-semibold text-primary hover:underline">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
