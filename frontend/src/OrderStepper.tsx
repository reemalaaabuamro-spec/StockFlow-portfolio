import { AlertTriangle, Check, CreditCard, PackageCheck, ShoppingCart, Truck, X, type LucideIcon } from "lucide-react";
import type { OrderStatus } from "@/components/StatusBadge";
import { Time } from "@/components/Time";

export interface Timeline {
  status: OrderStatus;
  created_at: string;
  payment_finished_at: string | null;
  shipping_queued_at: string | null;
  shipped_at: string | null;
}

type State = "done" | "current" | "waiting" | "failed" | "attention";

const STYLE: Record<State, string> = {
  done: "border-primary bg-primary text-white",
  current: "border-primary bg-card text-primary",
  waiting: "border-border bg-card text-muted-foreground",
  failed: "border-destructive bg-destructive text-white",
  attention: "border-[#c2560c] bg-[#fee6d5] text-[#8a3010]",
};

export function steps(order: Timeline): { label: string; icon: LucideIcon; state: State; time: string | null }[] {
  const { status, payment_finished_at: paidAt, shipping_queued_at: queuedAt, shipped_at: shippedAt } = order;
  // A shipment exists only for a paid order.
  const paid = queuedAt !== null || ["paid", "shipping_pending", "shipped", "shipping_review"].includes(status);
  const payment: State =
    status === "payment_failed" ? "failed"
    : status === "payment_review" || (status === "payment_conflict" && !paid) ? "attention"
    : paid ? "done" : "current";
  const shipping: State =
    status === "shipping_review" || (status === "payment_conflict" && paid && !shippedAt) ? "attention"
    : status === "shipped" || shippedAt ? "done"
    : paid ? "current" : "waiting";
  const shipped = status === "shipped" || shippedAt !== null;
  return [
    { label: "Placed", icon: ShoppingCart, state: "done", time: order.created_at },
    {
      label: payment === "failed" ? "Payment failed" : payment === "done" ? "Paid" : "Payment",
      icon: payment === "failed" ? X : payment === "attention" ? AlertTriangle : CreditCard,
      state: payment,
      time: paidAt,
    },
    { label: "Shipping", icon: shipping === "attention" ? AlertTriangle : Truck, state: shipping, time: queuedAt },
    { label: "Shipped", icon: shipped ? Check : PackageCheck, state: shipped ? "done" : "waiting", time: shippedAt },
  ];
}

export function OrderStepper({ order }: { order: Timeline }) {
  return (
    <ol className="flex">
      {steps(order).map(({ label, icon: Icon, state, time }, index) => (
        <li key={index} aria-current={state === "current" ? "step" : undefined} className="relative flex flex-1 flex-col items-center gap-2">
          {index > 0 && (
            <span
              className={`absolute top-8 right-1/2 h-1 w-full -translate-y-1/2 transition-colors duration-700 ${state === "waiting" ? "bg-border" : "bg-primary"}`}
            />
          )}
          <span className={`relative flex size-16 items-center justify-center rounded-full border-4 transition-colors duration-700 ${STYLE[state]}`}>
            {state === "current" && <span className="absolute inset-0 rounded-full border-4 border-primary opacity-40 motion-safe:animate-ping" />}
            <Icon className="size-7" />
          </span>
          <span className="text-lg font-bold">{label}</span>
          <span className="min-h-6 text-sm text-muted-foreground">{time && <Time value={time} />}</span>
        </li>
      ))}
    </ol>
  );
}
