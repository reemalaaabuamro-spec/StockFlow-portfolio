import { Link } from "react-router";
import type { OrderStatus } from "@/components/StatusBadge";
import { STATUSES } from "@/components/StatusBadge";
import { Stitches } from "@/components/Stitches";
import { Time } from "@/components/Time";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorMessage } from "@/ErrorMessage";
import { useApiQuery } from "@/session";

export interface OrderRow {
  id: number;
  status: OrderStatus;
  total_amount: string;
  item_count: number;
  created_at: string;
}

interface Column {
  title: string;
  statuses: OrderStatus[];
  tab: string; // the list that shows the rest
  color: string;
}

/** The way of an order, left to right. Failed payments are over and wait for nobody: they are in the list "All". */
const COLUMNS: Column[] = [
  { title: "Needs you", statuses: ["payment_review", "shipping_review", "payment_conflict"], tab: "attention", color: "bg-sidebar" },
  { title: "Awaiting payment", statuses: ["payment_pending"], tab: "active", color: "bg-[#80540a]" },
  { title: "Shipping", statuses: ["paid", "shipping_pending"], tab: "active", color: "bg-[#1c4e8a]" },
  { title: "Shipped", statuses: ["shipped"], tab: "shipped", color: "bg-primary" },
];
const SHOWN = 5;

export function OrderBoard() {
  return (
    <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {COLUMNS.map((column) => <BoardColumn key={column.title} {...column} />)}
    </div>
  );
}

function BoardColumn({ title, statuses, tab, color }: Column) {
  const query = new URLSearchParams([["limit", String(SHOWN)], ...statuses.map((status) => ["status", status])]);
  const orders = useApiQuery<{ items: OrderRow[]; next_cursor: string | null }>(["orders", "board", title], `/orders?${query}`);
  const items = orders.data?.items;
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <div className={`flex items-center justify-between rounded-md px-4 py-2.5 text-white ${color}`}>
        <h2 className="text-lg font-bold">{title}</h2>
        {items && <span className="font-display text-lg font-bold">{items.length}{orders.data?.next_cursor && "+"}</span>}
      </div>
      <ErrorMessage error={orders.error} />
      {orders.isPending && <Skeleton className="h-36" />}
      {items?.length === 0 && <p className="rounded-md border border-dashed px-4 py-6 text-center text-sm text-muted-foreground">Nothing here</p>}
      {items?.map((order) => <Ticket key={order.id} order={order} />)}
      {orders.data?.next_cursor && (
        <Link to={`/orders?tab=${tab}`} className="py-1 text-center text-sm font-semibold text-primary hover:underline">See all</Link>
      )}
    </section>
  );
}

function Ticket({ order }: { order: OrderRow }) {
  return (
    <Link to={`/orders/${order.id}`} aria-label={`Order ${order.id}, ${STATUSES[order.status].label}`}
      className="block overflow-hidden rounded-md border bg-card transition-colors hover:border-sidebar">
      <div className="h-6 border-b text-sidebar"><Stitches size={1.5} /></div>
      <div className="flex flex-col gap-1 p-4">
        <span className="flex items-baseline justify-between gap-2">
          <span className="font-display text-3xl leading-none font-bold">{order.id}</span>
          <span className="font-semibold tabular-nums">{order.total_amount}</span>
        </span>
        <span className="text-sm font-semibold">{STATUSES[order.status].label}</span>
        <span className="flex justify-between gap-2 text-sm text-muted-foreground">
          <span>{order.item_count} {order.item_count === 1 ? "item" : "items"}</span>
          <Time value={order.created_at} />
        </span>
      </div>
    </Link>
  );
}
