import { AlertTriangle, CheckCircle2, Clock, CreditCard, SearchCheck, Truck, XCircle, type LucideIcon } from "lucide-react";
import { Badge } from "@/components/ui/badge";

/** Every status of the API (app/orders/routes.py). Colour is never the only sign: icon and text too. */
export const STATUSES = {
  payment_pending: { label: "Awaiting payment", icon: Clock, style: "bg-[#fdf0d0] text-[#7c5008]" },
  paid: { label: "Paid", icon: CreditCard, style: "bg-[#dbe7fd] text-[#1a44b8]" },
  shipping_pending: { label: "Shipping", icon: Truck, style: "bg-[#ece3fd] text-[#5b21b6]" },
  shipped: { label: "Shipped", icon: CheckCircle2, style: "bg-[#d8f3df] text-[#14582c]" },
  payment_failed: { label: "Payment failed", icon: XCircle, style: "bg-[#fde0dd] text-[#9b1c12]" },
  payment_review: { label: "Payment review", icon: SearchCheck, style: "bg-[#fee6d5] text-[#8a3010]" },
  shipping_review: { label: "Shipping review", icon: SearchCheck, style: "bg-[#fee6d5] text-[#8a3010]" },
  payment_conflict: { label: "Payment conflict", icon: AlertTriangle, style: "bg-[#a11d33] text-white" },
} satisfies Record<string, { label: string; icon: LucideIcon; style: string }>;

export type OrderStatus = keyof typeof STATUSES;

export function StatusBadge({ status }: { status: OrderStatus }) {
  const { label, icon: Icon, style } = STATUSES[status];
  return (
    <Badge className={`gap-1.5 px-2.5 py-1 font-semibold ${style}`}>
      <Icon /> {label}
    </Badge>
  );
}
