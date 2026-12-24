import { ArrowLeft, RefreshCw } from "lucide-react";
import { Link, useParams } from "react-router";
import { PageHeader } from "@/components/PageHeader";
import { StatusBadge, type OrderStatus } from "@/components/StatusBadge";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { NotificationState, type Notification } from "./NotificationState";
import { OrderStepper, type Timeline } from "./OrderStepper";
import { useApiQuery } from "./session";

interface Order extends Timeline {
  id: number;
  total_amount: string;
  tracking_number: string | null;
  notification: Notification;
  items: { product_id: number; sku: string; name: string; quantity: number; unit_price: string }[];
}

/** Statuses that the workers still move on by themselves. The others wait for a person, or are the end.
 *  Even an end can later become a conflict (a late webhook): the Refresh button shows it. */
const MOVING: OrderStatus[] = ["payment_pending", "paid", "shipping_pending"];
const POLL_MS = 1000;

export function OrderPage() {
  const id = useParams().id ?? "";
  const valid = /^[1-9]\d*$/.test(id);
  const order = useApiQuery<Order>(["order", id], `/orders/${id}`, {
    enabled: valid,
    refetchInterval: (data) => (data && MOVING.includes(data.status) ? POLL_MS : false),
  });
  const data = order.data;

  return (
    <>
      <Link to="/orders" className="mb-3 inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline">
        <ArrowLeft className="size-4" /> All orders
      </Link>
      <PageHeader title={`Order #${id}`} description={data && MOVING.includes(data.status) ? "Updating by itself…" : "Order details."}>
        {data && (
          <div className="flex items-center gap-3">
            <StatusBadge status={data.status} />
            <Button variant="outline" size="lg" onClick={() => void order.refetch()}>
              <RefreshCw className={order.isFetching ? "animate-spin" : ""} /> Refresh
            </Button>
          </div>
        )}
      </PageHeader>
      {!valid && <ErrorMessage error={{ message: "Not found. An order number is a positive whole number." }} />}
      <ErrorMessage error={order.error} />
      {order.isLoading && (
        <Card>
          <TableSkeleton />
        </Card>
      )}
      {data && (
        <div className="flex flex-col gap-6">
          <Card>
            <CardContent>
              <OrderStepper order={data} />
              <div className="mt-4">
                <NotificationState order={data.id} state={data.notification ?? null} onRetried={() => void order.refetch()} />
              </div>
            </CardContent>
          </Card>
          <Card className="gap-0 overflow-hidden py-0">
            <Table className="text-base">
              <TableHeader className="bg-muted">
                <TableRow>
                  <TableHead className="px-5">Product</TableHead>
                  <TableHead className="text-right">Quantity</TableHead>
                  <TableHead className="px-5 text-right">Unit price</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((item) => (
                  <TableRow key={item.product_id}>
                    <TableCell className="px-5 py-3.5 font-semibold">
                      {item.name} <span className="font-mono text-sm text-muted-foreground">{item.sku}</span>
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{item.quantity}</TableCell>
                    <TableCell className="px-5 text-right tabular-nums">{item.unit_price}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <div className="flex justify-between border-t px-5 py-4">
              <span className="text-muted-foreground">
                {data.tracking_number ? `Tracking number: ${data.tracking_number}` : "No tracking number yet"}
              </span>
              <span className="text-lg font-bold">Total {data.total_amount}</span>
            </div>
          </Card>
        </div>
      )}
    </>
  );
}
