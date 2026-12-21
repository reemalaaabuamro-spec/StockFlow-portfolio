import { AlertTriangle, Check, CheckCircle2, Circle, PackageMinus, SearchCheck, type LucideIcon } from "lucide-react";
import { Link } from "react-router";
import { Skeleton } from "@/components/ui/skeleton";

/** GET /dashboard (app/dashboard.py). */
export interface Dashboard {
  needs_attention: { payment_review: number; shipping_review: number; payment_conflict: number; open_conflicts: number | null };
  low_stock: { below: number; count: number };
  /** null for an employee: the checklist is for those who set a company up. team is null for a manager (only admins invite). */
  get_started: { warehouse: boolean; products: boolean; order: boolean; team: boolean | null } | null;
}

/** The orders waiting for a person: what the "Needs attention" tab lists. */
export const attentionOrders = (data: Dashboard) =>
  data.needs_attention.payment_review + data.needs_attention.shipping_review + data.needs_attention.payment_conflict;

const STEPS: { key: "warehouse" | "products" | "team" | "order"; label: string; to: string; action: string }[] = [
  { key: "warehouse", label: "Add a warehouse", to: "/inventory", action: "Open Stock" },
  { key: "products", label: "Add products, or upload a CSV file", to: "/products", action: "Open Products" },
  { key: "team", label: "Invite your team", to: "/team", action: "Open Team" },
  { key: "order", label: "Make your first order", to: "/orders/new", action: "New order" },
];

/** Steps are ticked by the server from the data, so doing the work in any order, anywhere, ticks them. */
export function GetStarted({ steps }: { steps: NonNullable<Dashboard["get_started"]> }) {
  const shown = STEPS.filter((step) => steps[step.key] !== null);
  const done = shown.filter((step) => steps[step.key]).length;
  if (done === shown.length) return null;
  return (
    <section aria-label="Get started" className="mb-6 rounded-xl border bg-card p-6 shadow-sm">
      <div className="mb-4 flex items-baseline justify-between">
        <h2 className="text-xl font-bold">Get started</h2>
        <span className="text-sm font-semibold text-muted-foreground">{done} of {shown.length} done</span>
      </div>
      <ol className="flex flex-col divide-y">
        {shown.map(({ key, label, to, action }) => {
          const ticked = steps[key] === true;
          return (
            <li key={key} className="flex items-center gap-3 py-3">
              {ticked ? (
                <span className="flex size-6 items-center justify-center rounded-full bg-primary text-primary-foreground">
                  <Check className="size-4" aria-label="Done" />
                </span>
              ) : (
                <Circle className="size-6 text-muted-foreground" aria-label="Not done yet" />
              )}
              <Link to={to} className={`font-semibold ${ticked ? "text-muted-foreground line-through" : "text-primary hover:underline"}`}>
                {label}
              </Link>
              {!ticked && <span className="ml-auto text-sm text-muted-foreground">{action} →</span>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

interface Card {
  label: string;
  value: number | null | undefined;
  icon: LucideIcon;
  to: string;
}

/** What waits for a person. A number above zero turns its card orange; with nothing waiting there is one green bar,
 *  not a row of zeros. */
export function AttentionCards({ data }: { data: Dashboard | undefined }) {
  const attention = data?.needs_attention;
  const cards: Card[] = [
    { label: "Payment review", value: attention?.payment_review, icon: SearchCheck, to: "/orders?tab=attention" },
    { label: "Shipping review", value: attention?.shipping_review, icon: SearchCheck, to: "/orders?tab=attention" },
    { label: "Open conflicts", value: data ? attention?.open_conflicts : undefined, icon: AlertTriangle, to: "/conflicts" },
    { label: `Low stock (under ${data?.low_stock.below ?? 10})`, value: data?.low_stock.count, icon: PackageMinus, to: "/inventory" },
  ].filter((card) => card.value !== null);
  if (data && cards.every((card) => card.value === 0)) {
    return (
      <section aria-label="Needs attention" className="mb-6 flex items-center gap-3 rounded-xl bg-[#d8f3df] px-6 py-4 text-[#14582c]">
        <CheckCircle2 className="size-6" />
        <p className="font-bold">All clear</p>
        <p>Nothing needs a person right now.</p>
      </section>
    );
  }
  return (
    <section aria-label="Needs attention" className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
      {cards.map(({ label, value, icon: Icon, to }) => {
        const waiting = (value ?? 0) > 0;
        return (
          <Link
            key={label}
            to={to}
            className={`flex flex-col gap-2 rounded-xl border p-5 shadow-sm transition-colors ${
              waiting ? "border-[#f0a56b] bg-[#fee6d5] text-[#8a3010] hover:bg-[#fddcc3]" : "bg-card hover:bg-muted"
            }`}
          >
            <span className="flex items-center gap-2 text-sm font-semibold">
              <Icon className="size-5" /> {label}
            </span>
            {value === undefined ? (
              <Skeleton className="h-9 w-12" />
            ) : (
              <span className="text-3xl font-extrabold tabular-nums">{value}</span>
            )}
          </Link>
        );
      })}
    </section>
  );
}
