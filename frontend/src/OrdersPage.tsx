import { useInfiniteQuery } from "@tanstack/react-query";
import { ClipboardList, RefreshCw } from "lucide-react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { NativeSelect } from "@/components/NativeSelect";
import { PageHeader } from "@/components/PageHeader";
import { STATUSES, StatusBadge, type OrderStatus } from "@/components/StatusBadge";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useScopedKey } from "./session";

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

export function OrdersPage() {
  const [params, setParams] = useSearchParams();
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

  async function loadMore() {
    const result = await orders.fetchNextPage();
    if (result.error) toast.error(result.error.message);
  }

  return (
    <>
      <PageHeader title="Orders" description="Newest first.">
        <div className="flex items-end gap-2">
          <label className="flex flex-col gap-1 text-sm font-semibold">
            Status
            <NativeSelect value={status ?? ""} onChange={(e) => setParams(e.target.value ? { status: e.target.value } : {})}>
              <option value="">All statuses</option>
              {Object.entries(STATUSES).map(([value, { label }]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </NativeSelect>
          </label>
          <Button variant="outline" size="lg" disabled={orders.isFetching} onClick={() => void orders.refetch()}>
            <RefreshCw className={orders.isFetching ? "animate-spin" : ""} /> Refresh
          </Button>
        </div>
      </PageHeader>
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
                  <TableHead className="px-5 text-right">Created (server time)</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((order) => (
                  <TableRow key={order.id}>
                    <TableCell className="px-5 py-3.5 font-bold">#{order.id}</TableCell>
                    <TableCell><StatusBadge status={order.status} /></TableCell>
                    <TableCell className="text-right tabular-nums">{order.item_count}</TableCell>
                    <TableCell className="text-right font-semibold tabular-nums">{order.total_amount}</TableCell>
                    {/* The API sends no time zone, so the text is shown as it is, not converted. */}
                    <TableCell className="px-5 text-right text-muted-foreground tabular-nums">
                      {order.created_at.slice(0, 16).replace("T", " ")}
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
