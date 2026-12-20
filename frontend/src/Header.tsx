import { useState } from "react";
import { NavLink } from "react-router";
import { DEMO_COMPANIES, DEMO_PASSWORD, demoEmail, showDemoAccounts } from "./demoAccounts";
import { useSession } from "./session";

export function Header() {
  const { session, busy, login, logout } = useSession();
  const [error, setError] = useState<string | null>(null);

  // Same role in the other company. The address stays, so Noor's order page asked as Quds shows 404.
  const role = session?.me.role ?? "admin";

  async function switchTo(company: string) {
    setError(null);
    try {
      await login(demoEmail(company, role), DEMO_PASSWORD);
    } catch (failure) {
      setError((failure as Error).message);
    }
  }

  return (
    <header>
      <strong>StockFlow</strong>
      <nav>
        <NavLink to="/inventory">Stock</NavLink>
      </nav>
      <span className="who">
        {session ? `${session.me.organization.name} · ${session.me.role} · ${session.me.email}` : "Switching…"}
      </span>
      {showDemoAccounts &&
        DEMO_COMPANIES.map((company) => (
          <button key={company} disabled={busy} onClick={() => void switchTo(company)}>
            Switch to {company}
          </button>
        ))}
      <button onClick={() => logout()}>Log out</button>
      {error && <span className="error" role="alert">{error}</span>}
    </header>
  );
}
