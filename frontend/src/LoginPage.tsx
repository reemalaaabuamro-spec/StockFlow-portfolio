import { useState, type FormEvent } from "react";
import { DEMO_COMPANIES, DEMO_PASSWORD, DEMO_ROLES, demoEmail, showDemoAccounts } from "./demoAccounts";
import { useSession } from "./session";

export function LoginPage() {
  const { login, busy, notice } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function signIn(email: string, password: string) {
    setError(null);
    try {
      await login(email, password);
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void signIn(email, password);
  }

  return (
    <main className="narrow">
      <h1>StockFlow</h1>
      {notice && <p className="notice">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <form onSubmit={submit}>
        <label>
          Email
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Password
          <input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
      {showDemoAccounts && (
        <section>
          <h2>Demo accounts</h2>
          {DEMO_COMPANIES.map((company) => (
            <div key={company} className="row">
              <strong className="company">{company}</strong>
              {DEMO_ROLES.map((role) => (
                <button
                  key={role}
                  type="button"
                  disabled={busy}
                  aria-label={`${company} ${role}`}
                  onClick={() => void signIn(demoEmail(company, role), DEMO_PASSWORD)}
                >
                  {role}
                </button>
              ))}
            </div>
          ))}
        </section>
      )}
    </main>
  );
}
