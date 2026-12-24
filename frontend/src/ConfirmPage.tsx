import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { ApiError, request } from "@/api";
import { AuthLayout, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { ResendEmail } from "@/components/ResendEmail";
import { ErrorMessage } from "./ErrorMessage";

/** Where the link in the confirmation email lands: /confirm#code=... The code is after the #, so it never
 *  reaches a web server or a log, and it is sent with POST: a program that merely opens the link
 *  (a mail scanner, a preview) changes nothing and does not use the code up.
 *  It asks for the password: otherwise the owner of an address could switch on an account a stranger made for it. */
export function ConfirmPage() {
  const { hash } = useLocation();
  const navigate = useNavigate();
  const [code] = useState(() => new URLSearchParams(hash.slice(1)).get("code"));
  const [failed, setFailed] = useState(code === null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (hash) navigate("/confirm", { replace: true }); // the code leaves the address bar
  }, [hash, navigate]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await request("/auth/confirm", { method: "POST", body: { code, password } });
      navigate("/", { replace: true, state: { notice: "Email confirmed, please sign in." } });
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 404) setFailed(true);
      else setError((failure as Error).message); // a wrong password or no answer: the link may still work
      setBusy(false);
    }
  }

  if (!failed)
    return (
      <AuthLayout title="Confirm your email" description="Enter the password you chose when you registered.">
        <ErrorMessage error={error ? { message: error } : null} />
        <form onSubmit={submit} className="flex flex-col gap-5">
          <PasswordField autoComplete="current-password" placeholder="Your password" maxLength={72} value={password} onChange={setPassword} />
          <SubmitButton busy={busy} label="Confirm email" busyLabel="Confirming…" />
        </form>
        <p className="mt-6 text-center text-muted-foreground">
          Not the password you chose, or you never registered? <Link to="/register" className="font-semibold text-primary hover:underline">Register again</Link>
        </p>
      </AuthLayout>
    );
  return (
    <AuthLayout title="This link did not work" description="It may have been used already, or it has expired. Ask for a new one.">
      <ResendEmail />
      <p className="mt-6 text-center text-muted-foreground">
        Already confirmed? <Link to="/" className="font-semibold text-primary hover:underline">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
