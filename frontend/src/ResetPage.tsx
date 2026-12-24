import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { ApiError, request } from "@/api";
import { AuthLayout, NEW_PASSWORD, PasswordField, SubmitButton } from "@/components/AuthLayout";
import { ErrorMessage } from "./ErrorMessage";
import { useSession } from "./session";

/** Where the link in the "forgotten password" email lands: /reset#code=... As on the other pages, the code never
 *  reaches a web server and leaves the address bar at once. Also shown to someone signed in. */
export function ResetPage() {
  const { session, logout } = useSession();
  const { hash } = useLocation();
  const navigate = useNavigate();
  const [code] = useState(() => new URLSearchParams(hash.slice(1)).get("code"));
  const [failed, setFailed] = useState(code === null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (hash) navigate("/reset", { replace: true });
  }, [hash, navigate]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await request("/auth/reset-password", { method: "POST", body: { code, password } });
      if (session) logout(); // this browser may be signed in to another account: start clean either way
      navigate("/", { replace: true, state: { notice: "Password changed, please sign in." } });
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 404) setFailed(true);
      else setError((failure as Error).message);
      setBusy(false);
    }
  }

  if (failed)
    return (
      <AuthLayout title="This link did not work" description="It may have been used already, or it has expired.">
        <Link to="/forgot" className="font-semibold text-primary hover:underline">Ask for a new link</Link>
      </AuthLayout>
    );
  return (
    <AuthLayout title="Choose a new password" description="You will be signed out everywhere and sign in with the new one.">
      <ErrorMessage error={error ? { message: error } : null} />
      <form onSubmit={submit} className="flex flex-col gap-5">
        <PasswordField {...NEW_PASSWORD} value={password} onChange={setPassword} />
        <SubmitButton busy={busy} label="Change password" busyLabel="Changing…" />
      </form>
    </AuthLayout>
  );
}
