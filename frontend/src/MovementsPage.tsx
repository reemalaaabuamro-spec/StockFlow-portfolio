import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowLeft, History } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Time } from "@/components/Time";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useScopedKey } from "./session";

const PAGE_SIZE = 50;

interface Movement {
  id: number;
  product_id: number;
  product_sku: string;
  product_name: string;
  warehouse_id: number;
  warehouse_name: string;
  change: number;
  reason: string;
  order_id: number | null;
  created_at: string;
}

interface MovementPage {
  items: Movement[];
  next_cursor: string | null;
}

const REASONS: Record<string, string> = { receipt: "Received", order: "Order", release: "Order failed, stock returned" };

const positiveInteger = (value: string | null) => (value && /^[1-9]\d*$/.test(value) ? Number(value) : null);

/** Why did a quantity change? One product (in every warehouse) or one warehouse (every product), newest first.
 *  The choice lives in the address: ?product=5 or ?warehouse=2. */
export function MovementsPage() {
  const [params] = useSearchParams();
  const product = positiveInteger(params.get("product"));
  const warehouse = positiveInteger(params.get("warehouse"));
  // The server wants exactly one. Anything else is not asked at all.
  const filter = product !== null && warehouse === null ? `product_id=${product}` : warehouse !== null && product === null ? `warehouse_id=${warehouse}` : null;
  const api = useApi();
  const scoped = useScopedKey();

  const history = useInfiniteQuery({
    queryKey: scoped("movements", filter),
    queryFn: ({ pageParam }) => {
      const query = new URLSearchParams(filter ?? "");
      query.set("limit", String(PAGE_SIZE));
      if (pageParam) query.set("cursor", pageParam);
      return api<MovementPage>(`/stock-movements?${query}`);
    },
    enabled: filter !== null,
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const rows = history.data?.pages.flatMap((page) => page.items);
  const first = rows?.[0];
  const title = product !== null ? (first ? `History of ${first.product_name}` : "Product history") : "Warehouse history";

  async function loadMore() {
    const result = await history.fetchNextPage();
    if (result.error) toast.error(result.error.message);
  }

  return (
    <>
      <Link to="/inventory" className="mb-3 inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">
        <ArrowLeft className="size-4" /> Stock
      </Link>
      <PageHeader
        title={title}
        description={product !== null ? "Every change of this product, in every warehouse. Newest first." : "Every change in this warehouse. Newest first."}
      />
      {filter === null && (
        <Card className="gap-0 overflow-hidden py-0">
          <EmptyState icon={History} title="Choose what to look at" text="Open the history of a product or of a warehouse from the Stock page." />
        </Card>
      )}
      <ErrorMessage error={history.error} />
      {filter !== null && !history.error && (
        <Card className="gap-0 overflow-hidden py-0">
          {history.isPending && <TableSkeleton rows={8} />}
          {rows?.length === 0 && <EmptyState icon={History} title="Nothing happened yet" text="Receipts and orders appear here as they happen." />}
          {rows && rows.length > 0 && (
            <Table className="text-base">
              <TableHeader className="bg-muted">
                <TableRow>
                  <TableHead className="px-5">When</TableHead>
                  <TableHead>{product !== null ? "Warehouse" : "Product"}</TableHead>
                  <TableHead className="text-right">Change</TableHead>
                  <TableHead>Reason</TableHead>
                  <TableHead className="px-5 text-right">Order</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => (
                  <TableRow key={row.id}>
                    <TableCell className="px-5 py-3.5 text-muted-foreground"><Time value={row.created_at} /></TableCell>
                    <TableCell className="font-semibold">
                      {product !== null ? row.warehouse_name : (
                        <>
                          {row.product_name} <span className="font-mono text-sm font-normal text-muted-foreground">{row.product_sku}</span>
                        </>
                      )}
                    </TableCell>
                    <TableCell className={`text-right font-bold tabular-nums ${row.change < 0 ? "text-destructive" : "text-emerald-700"}`}>
                      {row.change > 0 ? `+${row.change}` : row.change}
                    </TableCell>
                    <TableCell>{REASONS[row.reason] ?? row.reason}</TableCell>
                    <TableCell className="px-5 text-right font-bold">
                      {row.order_id === null ? "—" : <Link to={`/orders/${row.order_id}`} className="text-primary hover:underline">#{row.order_id}</Link>}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      )}
      {history.hasNextPage && (
        <div className="mt-4 flex justify-center">
          <Button variant="outline" size="lg" disabled={history.isFetching} onClick={() => void loadMore()}>
            {history.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      )}
    </>
  );
}
