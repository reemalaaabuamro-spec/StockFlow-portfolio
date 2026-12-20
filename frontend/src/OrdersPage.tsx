import { useInfiniteQuery } from "@tanstack/react-query";
import { ClipboardList, RefreshCw } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { STATUSES, StatusBadge, type OrderStatus } from "@/components/StatusBadge";
import { Skeleton } from "@/components/ui/skeleton";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Time } from "@/components/Time";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey } from "./session";

const PAGE_SIZE = 20;

interface OrderRow {
  id: number;
  status: OrderStatus;
  total_amount: string;
  item_count: number;
  created_at: string;
}

interface OrderPage {
  items: OrderRow[];
  next_cursor: string | null;
}

interface Summary {
  payment_review: number;
  shipping_review: number;
  open_conflicts: number | null; // null: not an admin
}

/** What waits for a person. A card with a status filters the list. */
function SummaryStrip({ data, choose }: { data: Summary | undefined; choose: (status: OrderStatus) => void }) {
  const cards: { label: string; value: number | null | undefined; status?: OrderStatus }[] = [
    { label: "Payment review", value: data?.payment_review, status: "payment_review" },
    { label: "Shipping review", value: data?.shipping_review, status: "shipping_review" },
    { label: "Open conflicts", value: data ? data.open_conflicts : undefined }, // no screen for them yet
  ];
  return (
    <section aria-label="Needs attention" className="mb-6 flex divide-x overflow-hidden rounded-xl border bg-card shadow-sm">
      {cards.filter((card) => card.value !== null).map(({ label, value, status }) => {
        const body = (
          <>
            <span className="text-sm font-semibold text-muted-foreground">{label}</span>
            {value === undefined ? (
              <Skeleton className="h-9 w-12" />
            ) : (
              <span className={`text-3xl font-extrabold tabular-nums ${(value ?? 0) > 0 ? "text-destructive" : ""}`}>{value}</span>
            )}
          </>
        );
        const style = "flex flex-1 flex-col items-start gap-1 px-6 py-4 text-left";
        return status ? (
          <button key={label} type="button" className={`${style} transition-colors hover:bg-muted`} onClick={() => choose(status)}>{body}</button>
        ) : (
          <div key={label} className={style}>{body}</div>
        );
      })}
    </section>
  );
}

export function OrdersPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const asked = params.get("status");
  const status = asked && Object.hasOwn(STATUSES, asked) ? (asked as OrderStatus) : null;
  const api = useApi();
  const scoped = useScopedKey();

  // The filter is part of the key: each filter keeps its own pages and its own cursor.
  const orders = useInfiniteQuery({
    queryKey: scoped("orders", status),
    queryFn: ({ pageParam }) => {
      const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
      if (status) query.set("status", status);
      if (pageParam) query.set("cursor", pageParam);
      return api<OrderPage>(`/orders?${query}`);
    },
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const rows = orders.data?.pages.flatMap((page) => page.items);
  const summary = useApiQuery<Summary>(["summary"], "/orders/summary");
  const choose = (value: string | null) => setParams(value ? { status: value } : {});
  const tabs: [string | null, string][] = [[null, "All"], ...Object.entries(STATUSES).map(([value, { label }]): [string, string] => [value, label])];

  function refresh() {
    void orders.refetch();
    void summary.refetch();
  }

  async function loadMore() {
    const result = await orders.fetchNextPage();
    if (result.error) toast.error(result.error.message);
  }

  return (
    <>
      <PageHeader title="Orders" description="Newest first.">
        <div className="flex gap-2">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              navigate(`/orders/${new FormData(event.currentTarget).get("order")}`);
            }}
          >
            <Input name="order" type="number" min={1} required aria-label="Open order number" placeholder="Open order #" className="h-10 w-40 bg-card" />
          </form>
          <Button variant="outline" size="lg" disabled={orders.isFetching} onClick={refresh}>
            <RefreshCw className={orders.isFetching ? "animate-spin" : ""} /> Refresh
          </Button>
        </div>
      </PageHeader>
      <ErrorMessage error={summary.error} />
      {!summary.error && <SummaryStrip data={summary.data} choose={choose} />}
      <div role="group" aria-label="Status" className="mb-4 flex flex-wrap gap-x-1 border-b">
        {tabs.map(([value, label]) => (
          <button
            key={label}
            type="button"
            aria-pressed={status === value}
            onClick={() => choose(value)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-semibold transition-colors ${
              status === value ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      <ErrorMessage error={orders.error} />
      {(rows || orders.isPending) && (
        <Card className="gap-0 overflow-hidden py-0">
          {orders.isPending && <TableSkeleton rows={8} />}
          {rows?.length === 0 && (
            <EmptyState
              icon={ClipboardList}
              title={status ? "No orders with this status" : "No orders yet"}
              text={status ? "Choose another status to see other orders." : "New orders of your company appear here."}
            />
          )}
          {rows && rows.length > 0 && (
            <Table className="text-base">
              <TableHeader className="bg-muted">
                <TableRow>
                  <TableHead className="px-5">Order</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Items</TableHead>
                  <TableHead className="text-right">Total</TableHead>
                  <TableHead className="px-5 text-right">Created</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((order) => (
                  <TableRow key={order.id}>
                    <TableCell className="px-5 py-3.5 font-bold">
                      <Link to={`/orders/${order.id}`} className="text-primary hover:underline">#{order.id}</Link>
                    </TableCell>
                    <TableCell><StatusBadge status={order.status} /></TableCell>
                    <TableCell className="text-right tabular-nums">{order.item_count}</TableCell>
                    <TableCell className="text-right font-semibold tabular-nums">{order.total_amount}</TableCell>
                    <TableCell className="px-5 text-right text-muted-foreground">
                      <Time value={order.created_at} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      )}
      {orders.hasNextPage && (
        <div className="mt-4 flex justify-center">
          <Button variant="outline" size="lg" disabled={orders.isFetching} onClick={() => void loadMore()}>
            {orders.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      )}
    </>
  );
}
