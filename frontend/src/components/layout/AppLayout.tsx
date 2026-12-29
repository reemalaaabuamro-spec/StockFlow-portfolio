import { AlertTriangle, ClipboardList, LogOut, Package, PlusCircle, Sparkles, Tag, Truck, Upload, Users, Warehouse, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { NavLink } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { DEMO_COMPANIES, DEMO_PASSWORD, demoEmail, showDemoAccounts } from "@/demoAccounts";
import { useApiQuery, useSession } from "@/session";
import { Stitches } from "@/components/Stitches";
import { AccountMenu } from "@/components/layout/AccountMenu";
import { greeting } from "@/lib/greeting";
import type { Dashboard } from "@/components/DashboardTop";

// A screen gets its link here when it exists. `roles` only tidies the menu: the server checks every request.
// "New order" is not in the groups: it is the button above them.
const GROUPS: { title: string; links: { to: string; label: string; icon: LucideIcon; roles?: string[] }[] }[] = [
  {
    title: "Operations",
    links: [
      { to: "/orders", label: "Orders", icon: ClipboardList },
      { to: "/inventory", label: "Stock", icon: Package },
      { to: "/assistant", label: "Assistant", icon: Sparkles },
    ],
  },
  {
    title: "Catalog",
    links: [
      { to: "/products", label: "Products", icon: Tag },
      { to: "/suppliers", label: "Suppliers", icon: Truck },
      { to: "/import", label: "Import CSV", icon: Upload, roles: ["admin", "manager"] },
    ],
  },
  {
    title: "Admin",
    links: [
      { to: "/conflicts", label: "Conflicts", icon: AlertTriangle, roles: ["admin"] },
      { to: "/team", label: "Team", icon: Users, roles: ["admin"] },
    ],
  },
];

export function AppLayout({ children }: { children: ReactNode }) {
  const role = useSession().session?.me.role ?? "";
  // The same query as the home page, so the number is shared and costs nothing extra there. Admins only: it is their count.
  const dashboard = useApiQuery<Dashboard>(["dashboard"], "/dashboard", { enabled: role === "admin" });
  const conflicts = dashboard.data?.needs_attention.open_conflicts ?? 0;
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-60 shrink-0 bg-sidebar text-sidebar-foreground">
        <div className="flex min-w-0 flex-1 flex-col gap-1 overflow-y-auto p-4">
          <p className="mb-5 flex items-center gap-2 px-2 font-display text-2xl font-bold text-white">
            <Warehouse className="size-6" /> StockFlow
          </p>
          <NavLink
            to="/orders/new"
            end
            className="mb-3 flex items-center justify-center gap-2 rounded-xl bg-primary px-3 py-3 font-bold text-primary-foreground shadow-sm transition-colors hover:bg-primary/90"
          >
            <PlusCircle className="size-5" /> New order
          </NavLink>
          <nav className="flex flex-col gap-4">
            {GROUPS.map(({ title, links }) => {
              const shown = links.filter((link) => !link.roles || link.roles.includes(role));
              if (shown.length === 0) return null;
              return (
                <div key={title} className="flex flex-col gap-1">
                  <p className="px-3 text-xs font-bold tracking-wider text-sidebar-foreground/75 uppercase">{title}</p>
                  {shown.map(({ to, label, icon: Icon }) => (
                    <NavLink
                      key={to}
                      to={to}
                      end
                      className={({ isActive }) =>
                        `flex items-center gap-3 rounded-lg px-3 py-2.5 font-medium transition-colors ${isActive ? "bg-white font-semibold text-sidebar" : "hover:bg-sidebar-active hover:text-white"}`
                      }
                    >
                      <Icon className="size-5" /> {label}
                      {to === "/conflicts" && conflicts > 0 && (
                        <span aria-label={`${conflicts} open`} className="ml-auto rounded-full bg-thread px-2 py-0.5 text-xs font-bold text-[#2b1a00] tabular-nums">
                          {conflicts}
                        </span>
                      )}
                    </NavLink>
                  ))}
                </div>
              );
            })}
          </nav>
        </div>
        <div className="w-6 shrink-0 text-[#f0c9c4]"><Stitches size={1.5} /></div>
      </aside>
      <div className="min-w-0 flex-1">
        <div className="h-12 border-b-2 border-sidebar text-sidebar"><Stitches /></div>
        <TopBar />
        <SessionNotice />
        {children}
      </div>
    </div>
  );
}

/** Said inside the app, when this tab moved to the account another tab signed in (the login page shows the others). */
function SessionNotice() {
  const { session, notice } = useSession();
  if (!session || !notice) return null;
  return (
    <p role="status" className="mx-8 mt-4 rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">
      {notice}
    </p>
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
            <p className="font-display text-xl font-bold">{greeting(session.me.name)}</p>
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              {session.me.organization.name}
              <span className="rounded-full bg-secondary px-2.5 py-0.5 text-xs font-semibold text-foreground capitalize">{session.me.role}</span>
            </p>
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
      <AccountMenu />
      <Button variant="outline" size="sm" onClick={() => logout()}>
        <LogOut /> Log out
      </Button>
    </header>
  );
}
