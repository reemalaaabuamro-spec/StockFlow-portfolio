import { ArrowRight, Building2, Eye, EyeOff, Lock, Mail, PackageCheck, ShieldCheck, Warehouse } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorMessage } from "./ErrorMessage";
import { DEMO_COMPANIES, DEMO_PASSWORD, DEMO_ROLES, demoEmail, showDemoAccounts } from "./demoAccounts";
import { useSession } from "./session";

// Each one is a property of the backend that has tests. Keep it that way.
const POINTS = [
  { icon: PackageCheck, title: "Never oversell", text: "Stock is checked and taken in one step." },
  { icon: ShieldCheck, title: "Never charge twice", text: "Even when a server crashes mid-payment." },
  { icon: Building2, title: "Your data stays yours", text: "Each company sees only its own." },
];

const FIELD = "h-12 rounded-xl border-transparent bg-muted pl-11 text-base shadow-none md:text-base";
const FIELD_ICON = "pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted-foreground";

export function LoginPage() {
  const { login, busy, notice } = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [visible, setVisible] = useState(false);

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
    <div className="grid min-h-screen grid-cols-1 lg:grid-cols-2">
      <section className="hidden flex-col justify-between bg-linear-to-br from-[#0f766e] via-[#0b554f] to-[#052b29] p-14 text-white lg:flex">
        <p className="flex items-center gap-3 text-2xl font-bold">
          <Warehouse className="size-8" /> StockFlow
        </p>
        <div>
          <h1 className="max-w-lg text-5xl leading-tight font-extrabold tracking-tight">Orders you can trust, even on a bad day.</h1>
          <ul className="mt-10 flex flex-col gap-6">
            {POINTS.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex items-center gap-4">
                <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-white/12 ring-1 ring-white/20">
                  <Icon className="size-6" />
                </span>
                <span>
                  <span className="block text-lg font-bold">{title}</span>
                  <span className="text-white/80">{text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-sm text-white/70">Payments and shipping are simulated.</p>
      </section>

      <main className="flex flex-col items-center justify-center bg-card p-8">
        <div className="w-full max-w-md">
          <h2 className="text-4xl font-extrabold tracking-tight">Welcome back</h2>
          <p className="mt-2 mb-8 text-muted-foreground">Sign in to your company.</p>
          {notice && <p className="mb-4 rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">{notice}</p>}
          <ErrorMessage error={error ? { message: error } : null} />
          <form onSubmit={submit} className="flex flex-col gap-5">
            <div className="flex flex-col gap-2">
              <Label htmlFor="email">Email</Label>
              <div className="relative">
                <Mail className={FIELD_ICON} />
                <Input id="email" type="email" required autoComplete="username" placeholder="you@company.com" className={FIELD}
                  value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="password">Password</Label>
              <div className="relative">
                <Lock className={FIELD_ICON} />
                <Input id="password" type={visible ? "text" : "password"} required autoComplete="current-password"
                  placeholder="Your password" className={`${FIELD} pr-12`} value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" aria-label={visible ? "Hide password" : "Show password"} onClick={() => setVisible(!visible)}
                  className="absolute top-1/2 right-2 -translate-y-1/2 rounded-lg p-2 text-muted-foreground hover:text-foreground">
                  {visible ? <EyeOff className="size-5" /> : <Eye className="size-5" />}
                </button>
              </div>
            </div>
            <Button disabled={busy} className="mt-2 h-13 rounded-full bg-sidebar text-base font-bold hover:bg-sidebar-active">
              {busy ? "Signing in…" : "Sign in"}
              <ArrowRight />
            </Button>
          </form>

          {showDemoAccounts && (
            <div className="mt-10 border-t pt-4 text-sm text-muted-foreground">
              <p className="mb-1">Demo accounts</p>
              {DEMO_COMPANIES.map((company) => (
                <div key={company} className="flex items-center gap-1">
                  <span className="w-12 font-semibold capitalize">{company}</span>
                  {DEMO_ROLES.map((role) => (
                    <button key={role} type="button" disabled={busy} aria-label={`${company} ${role}`}
                      onClick={() => void signIn(demoEmail(company, role), DEMO_PASSWORD)}
                      className="rounded-md px-2 py-1 capitalize underline-offset-4 hover:bg-muted hover:text-foreground hover:underline">
                      {role}
                    </button>
                  ))}
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
