import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { request } from "@/api";
import { AuthLayout } from "@/components/AuthLayout";
import { ResendEmail } from "@/components/ResendEmail";

/** Where the link in the confirmation email lands: /confirm#code=... The code is after the #, so it never
 *  reaches a web server or a log, and it is sent with POST: a program that merely opens the link
 *  (a mail scanner, a preview) changes nothing and does not use the code up. */
export function ConfirmPage() {
  const { hash } = useLocation();
  const navigate = useNavigate();
  const [code] = useState(() => new URLSearchParams(hash.slice(1)).get("code"));
  const [failed, setFailed] = useState(code === null);
  const started = useRef(false); // development mode runs effects twice; the code works only once

  useEffect(() => {
    if (hash) navigate("/confirm", { replace: true }); // the code leaves the address bar
    if (code === null || started.current) return;
    started.current = true;
    request("/auth/confirm", { method: "POST", body: { code } })
      .then(() => navigate("/", { replace: true, state: { notice: "Email confirmed, please sign in." } }))
      .catch(() => setFailed(true));
  }, [code, hash, navigate]);

  if (!failed) return <AuthLayout title="Confirming your email…" description="One moment." children={null} />;
  return (
    <AuthLayout title="This link did not work" description="It may have been used already, or it has expired. Ask for a new one.">
      <ResendEmail />
      <p className="mt-6 text-center text-muted-foreground">
        Already confirmed? <Link to="/" className="font-semibold text-primary hover:underline">Sign in</Link>
      </p>
    </AuthLayout>
  );
}
