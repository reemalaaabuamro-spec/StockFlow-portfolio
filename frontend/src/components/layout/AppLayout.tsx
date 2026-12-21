import { AlertTriangle, ClipboardList, LogOut, PlusCircle, Package, Tag, Truck, Upload, Users, Warehouse, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { NavLink } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DEMO_COMPANIES, DEMO_PASSWORD, demoEmail, showDemoAccounts } from "@/demoAccounts";
import { useSession } from "@/session";

// A screen gets its link here when it exists. `roles` only tidies the menu: the server checks every request.
const LINKS: { to: string; label: string; icon: LucideIcon; roles?: string[] }[] = [
  { to: "/orders", label: "Orders", icon: ClipboardList },
  { to: "/orders/new", label: "New order", icon: PlusCircle },
  { to: "/inventory", label: "Stock", icon: Package },
  { to: "/products", label: "Products", icon: Tag },
  { to: "/suppliers", label: "Suppliers", icon: Truck },
  { to: "/conflicts", label: "Conflicts", icon: AlertTriangle, roles: ["admin"] },
  { to: "/import", label: "Import CSV", icon: Upload, roles: ["admin", "manager"] },
  { to: "/team", label: "Team", icon: Users, roles: ["admin"] },
];

export function AppLayout({ children }: { children: ReactNode }) {
  const role = useSession().session?.me.role ?? "";
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-56 shrink-0 flex-col gap-1 bg-sidebar p-4 text-sidebar-foreground">
        <p className="mb-6 flex items-center gap-2 px-2 text-xl font-bold text-white">
          <Warehouse className="size-6" /> StockFlow
        </p>
        <nav className="flex flex-col gap-1">
          {LINKS.filter((link) => !link.roles || link.roles.includes(role)).map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2.5 font-medium transition-colors hover:bg-sidebar-active/70 hover:text-white ${isActive ? "bg-sidebar-active text-white" : ""}`
              }
            >
              <Icon className="size-5" /> {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <TopBar />
        {children}
      </div>
    </div>
  );
}

function TopBar() {
  const { session, busy, login, logout } = useSession();
  // Same role in the other company. The address stays, so Noor's order page asked as Quds shows 404.
  const role = session?.me.role ?? "admin";
  // A company someone registered has nothing to switch to. Kept while switching (no session yet).
  const isDemoAccount = !session || DEMO_COMPANIES.some((c) => session.me.email === demoEmail(c, session.me.role));

  async function switchTo(company: string) {
    try {
      await login(demoEmail(company, role), DEMO_PASSWORD);
      toast.success(`Now signed in to ${company === "noor" ? "Noor" : "Quds"} as ${role}`);
    } catch (failure) {
      toast.error((failure as Error).message);
    }
  }

  return (
    <header className="flex flex-wrap items-center justify-end gap-3 border-b bg-card px-8 py-3">
      <div className="mr-auto">
        {session ? (
          <>
            <p className="flex items-center gap-2 text-lg font-bold">
              {session.me.organization.name}
              <span className="rounded-full bg-secondary px-2.5 py-0.5 text-xs font-semibold capitalize">{session.me.role}</span>
            </p>
            <p className="text-sm text-muted-foreground">{session.me.email}</p>
          </>
        ) : (
          <p className="text-muted-foreground">Switching…</p>
        )}
      </div>
      {showDemoAccounts && isDemoAccount && (
        <div className="flex gap-1 rounded-xl bg-secondary p-1" role="group" aria-label="Demo company">
          {DEMO_COMPANIES.map((company) => {
            const current = session?.me.email.endsWith(`@${company}.example.com`) ?? false;
            return (
              <Button
                key={company}
                size="sm"
                variant={current ? "default" : "ghost"}
                className="capitalize"
                aria-label={`Switch to ${company}`}
                aria-pressed={current}
                disabled={busy}
                onClick={() => void (current || switchTo(company))}
              >
                {company}
              </Button>
            );
          })}
        </div>
      )}
      <Button variant="outline" size="sm" onClick={() => logout()}>
        <LogOut /> Log out
      </Button>
    </header>
  );
}
