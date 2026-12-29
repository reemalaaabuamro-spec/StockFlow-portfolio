import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, RefreshCw } from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { OrderBoard, type OrderRow } from "@/components/OrderBoard";
import { PageHeader } from "@/components/PageHeader";
import { AttentionCards, GetStarted, attentionOrders, type Dashboard } from "@/components/DashboardTop";
import { StatusBadge, type OrderStatus } from "@/components/StatusBadge";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Time } from "@/components/Time";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey } from "./session";

const PAGE_SIZE = 20;

interface OrderPage {
  items: OrderRow[];
  next_cursor: string | null;
}

/** The board, then lists. A list is a set of statuses: the API takes several (?status=a&status=b). */
const TABS = [
  { key: "board", label: "Board", statuses: [] as OrderStatus[] },
  { key: "all", label: "All", statuses: [] as OrderStatus[] },
  { key: "active", label: "Active", statuses: ["payment_pending", "paid", "shipping_pending"] as OrderStatus[] },
  { key: "shipped", label: "Shipped", statuses: ["shipped"] as OrderStatus[] },
  // Final states (shipped, payment_failed) are not here: nobody has to decide anything about them.
  { key: "attention", label: "Needs attention", statuses: ["payment_review", "shipping_review", "payment_conflict"] as OrderStatus[] },
];

export function OrdersPage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const tab = TABS.find((candidate) => candidate.key === params.get("tab")) ?? TABS[0]!;
  const board = tab.key === "board";
  const queryClient = useQueryClient();
  const api = useApi();
  const scoped = useScopedKey();

  // The filter is part of the key: each filter keeps its own pages and its own cursor.
  const orders = useInfiniteQuery({
    queryKey: scoped("orders", tab.key),
    queryFn: ({ pageParam }) => {
      const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
      for (const status of tab.statuses) query.append("status", status);
      if (pageParam) query.set("cursor", pageParam);
      return api<OrderPage>(`/orders?${query}`);
    },
    enabled: !board,
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const rows = orders.data?.pages.flatMap((page) => page.items);
  const dashboard = useApiQuery<Dashboard>(["dashboard"], "/dashboard");
  const choose = (key: string) => setParams(key === "board" ? {} : { tab: key });
  const waiting = dashboard.data ? attentionOrders(dashboard.data) : 0;
  // The checklist stays until every step is done; an employee has none.
  const checklist = dashboard.data?.get_started && Object.values(dashboard.data.get_started).includes(false) ? dashboard.data.get_started : null;

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: scoped("orders") });
    void dashboard.refetch();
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
      <ErrorMessage error={dashboard.error} />
      {checklist && <GetStarted steps={checklist} />}
      {!dashboard.error && <AttentionCards data={dashboard.data} />}
      <div role="group" aria-label="Orders" className="mb-4 flex flex-wrap gap-x-1 border-b">
        {TABS.map(({ key, label }) => (
          <button
            key={key}
            type="button"
            aria-pressed={tab.key === key}
            onClick={() => choose(key)}
            className={`-mb-px flex items-center gap-2 border-b-2 px-3 py-2 text-sm font-semibold transition-colors ${
              tab.key === key ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground"
            }`}
          >
            {label}
            {key === "attention" && waiting > 0 && (
              <span className="rounded-full bg-thread px-2 py-0.5 text-xs font-bold text-[#2b1a00] tabular-nums">{waiting}</span>
            )}
          </button>
        ))}
      </div>
      <ErrorMessage error={orders.error} />
      {board && !(checklist && !checklist.order) && <OrderBoard />}
      {!board && (rows || orders.isPending) && !(rows?.length === 0 && tab.key === "all" && checklist) && (
        <Card className="gap-0 overflow-hidden py-0">
          {orders.isPending && <TableSkeleton rows={8} />}
          {rows?.length === 0 && (
            <EmptyState
              icon={ClipboardList}
              title={tab.key !== "all" ? "No orders here" : "No orders yet"}
              text={tab.key !== "all" ? "Choose another tab to see other orders." : "New orders of your company appear here."}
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
