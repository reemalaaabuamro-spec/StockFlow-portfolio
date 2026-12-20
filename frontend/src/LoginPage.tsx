import { Warehouse } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorMessage } from "./ErrorMessage";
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
    <div className="grid min-h-screen grid-cols-1 md:grid-cols-2">
      <section className="hidden flex-col justify-center gap-4 bg-sidebar p-14 text-sidebar-foreground md:flex">
        <Warehouse className="size-12 text-white" />
        <h1 className="text-4xl font-bold text-white">StockFlow</h1>
        <p className="max-w-md text-lg">Inventory and orders for many companies. Each one sees only its own data.</p>
        <p className="text-sm opacity-80">Payments and shipping are simulated.</p>
      </section>
      <main className="flex flex-col items-center justify-center gap-4 p-6">
        <Card className="w-full max-w-md">
          <CardContent className="flex flex-col gap-4">
            <h2 className="text-2xl font-bold">Sign in</h2>
            {notice && <p className="rounded-lg bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">{notice}</p>}
            <ErrorMessage error={error ? { message: error } : null} />
            <form onSubmit={submit} className="flex flex-col gap-4">
              <div className="flex flex-col gap-2">
                <Label htmlFor="email">Email</Label>
                <Input id="email" type="email" required className="h-10" value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
              <div className="flex flex-col gap-2">
                <Label htmlFor="password">Password</Label>
                <Input id="password" type="password" required className="h-10" value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
              <Button size="lg" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</Button>
            </form>
          </CardContent>
        </Card>
        {showDemoAccounts && (
          <Card className="w-full max-w-md py-4">
            <CardContent className="flex flex-col gap-3">
              <h2 className="font-semibold">Demo accounts</h2>
              {DEMO_COMPANIES.map((company) => (
                <div key={company} className="flex items-center gap-2">
                  <strong className="w-16 capitalize">{company}</strong>
                  {DEMO_ROLES.map((role) => (
                    <Button
                      key={role}
                      type="button"
                      variant="outline"
                      size="sm"
                      className="flex-1 capitalize"
                      disabled={busy}
                      aria-label={`${company} ${role}`}
                      onClick={() => void signIn(demoEmail(company, role), DEMO_PASSWORD)}
                    >
                      {role}
                    </Button>
                  ))}
                </div>
              ))}
            </CardContent>
          </Card>
        )}
      </main>
    </div>
  );
}
