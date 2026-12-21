import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Boxes, History, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { NativeSelect } from "@/components/NativeSelect";
import { PageHeader } from "@/components/PageHeader";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey, useSession } from "./session";

const PAGE_SIZE = 50;

interface Warehouse {
  id: number;
  name: string;
}

interface StockRow {
  product_id: number;
  sku: string;
  name: string;
  price: string;
  quantity: number;
}

/** What a change of stock makes stale: the lists, the history, and the dashboard's low stock and checklist. */
function useRefresh() {
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  return () => Promise.all(["warehouses", "stock", "movements", "dashboard"].map((key) => queryClient.invalidateQueries({ queryKey: scoped(key) })));
}

function NewWarehouse({ onDone }: { onDone: (id: number) => void }) {
  const api = useApi();
  const refresh = useRefresh();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: () => api<{ id: number }>("/warehouses", { method: "POST", body: { name } }),
    onSuccess: (warehouse) => {
      toast.success(`Warehouse ${name} added`);
      setName("");
      onDone(warehouse.id);
    },
    onError: (error) => toast.error(error.message),
    onSettled: refresh,
  });
  return (
    <form onSubmit={(event) => { event.preventDefault(); create.mutate(); }} className="flex items-end gap-2">
      <label className="flex flex-col gap-1 text-sm font-semibold">
        New warehouse
        <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" className="h-10 w-48 bg-card" />
      </label>
      <Button size="lg" disabled={create.isPending}><Plus /> Add warehouse</Button>
    </form>
  );
}

/** Receiving is how stock exists at all: an order can only take what was received. */
function Receive({ warehouse, product, name }: { warehouse: number; product: number; name: string }) {
  const api = useApi();
  const refresh = useRefresh();
  const [quantity, setQuantity] = useState("");
  const receive = useMutation({
    mutationFn: () => api(`/warehouses/${warehouse}/receive`, { method: "POST", body: { product_id: product, quantity: Number(quantity) } }),
    onSuccess: () => {
      toast.success(`${quantity} of ${name} received`);
      setQuantity("");
    },
    onError: (error) => toast.error(error.message),
    onSettled: refresh,
  });
  return (
    <form onSubmit={(event) => { event.preventDefault(); receive.mutate(); }} className="inline-flex items-center gap-1">
      <Input type="number" required min={1} max={1_000_000} step={1} aria-label={`Quantity to receive of ${name}`} value={quantity}
        onChange={(e) => setQuantity(e.target.value)} placeholder="Qty" className="h-8 w-20 bg-card" />
      <Button size="sm" variant="outline" disabled={receive.isPending} aria-label={`Receive ${name}`}>Receive</Button>
    </form>
  );
}

const positiveInteger = (value: string | null) => (value && /^[1-9]\d*$/.test(value) ? Number(value) : null);

export function InventoryPage() {
  // The choice lives in the address, so it survives switching accounts: asking for the other
  // company's warehouse then shows the server's "not found".
  const [params, setParams] = useSearchParams();
  const canWrite = ["admin", "manager"].includes(useSession().session?.me.role ?? ""); // only tidies the page: the server checks every write
  const warehouses = useApiQuery<Warehouse[]>(["warehouses"], "/warehouses");
  const selected = positiveInteger(params.get("warehouse")) ?? warehouses.data?.[0]?.id ?? null;
  const page = positiveInteger(params.get("page")) ?? 1;

  // One row more than shown: its presence says whether there is a next page.
  const stock = useApiQuery<StockRow[]>(
    ["stock", selected, page],
    `/warehouses/${selected}/stock?limit=${PAGE_SIZE + 1}&offset=${(page - 1) * PAGE_SIZE}`,
    { enabled: selected !== null },
  );

  const choose = (id: number) => setParams({ warehouse: String(id), page: "1" });
  const show = (warehouse: number, page: number) => setParams({ warehouse: String(warehouse), page: String(page) });
  const rows = stock.data?.slice(0, PAGE_SIZE);
  const hasNext = (stock.data?.length ?? 0) > PAGE_SIZE;

  return (
    <>
      <PageHeader title="Products and stock" description="What each warehouse holds right now.">
        {selected !== null && warehouses.data?.some((w) => w.id === selected) && (
          <Button variant="outline" size="lg" asChild>
            <Link to={`/movements?warehouse=${selected}`}><History /> Warehouse history</Link>
          </Button>
        )}
        {warehouses.data && warehouses.data.length > 0 && (
          <label className="flex flex-col gap-1 text-sm font-semibold">
            Warehouse
            <NativeSelect value={selected ?? ""} onChange={(e) => show(Number(e.target.value), 1)}>
              {!warehouses.data.some((w) => w.id === selected) && <option value={selected ?? ""}>Choose a warehouse</option>}
              {warehouses.data.map((w) => (
                <option key={w.id} value={w.id}>{w.name}</option>
              ))}
            </NativeSelect>
          </label>
        )}
      </PageHeader>
      {canWrite && warehouses.data && (
        <div className="mb-4"><NewWarehouse onDone={choose} /></div>
      )}
      <ErrorMessage error={warehouses.error} />
      <ErrorMessage error={stock.error} />
      {!warehouses.error && !stock.error && (
        <Card className="gap-0 overflow-hidden py-0">
          {(warehouses.isLoading || stock.isLoading) && <TableSkeleton />}
          {warehouses.data?.length === 0 && <EmptyState icon={Boxes} title="No warehouses yet" text={canWrite ? "Add your first warehouse above. Stock appears here once it exists." : "Stock appears here once a warehouse exists."} />}
          {rows && rows.length === 0 && <EmptyState icon={Boxes} title="No products yet" text="Add products or import a CSV file." />}
          {selected !== null && rows && rows.length > 0 && (
            <Table className="text-base">
              <TableHeader className="bg-muted">
                <TableRow>
                  <TableHead className="px-5">SKU</TableHead>
                  <TableHead>Product</TableHead>
                  <TableHead className="text-right">Price</TableHead>
                  <TableHead className="text-right">Quantity</TableHead>
                  <TableHead className="px-5" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => (
                  <TableRow key={row.product_id}>
                    <TableCell className="px-5 py-3.5 font-mono text-sm text-muted-foreground">{row.sku}</TableCell>
                    <TableCell className="font-semibold">{row.name}</TableCell>
                    <TableCell className="text-right tabular-nums">{row.price}</TableCell>
                    <TableCell className={`text-right font-bold tabular-nums ${row.quantity === 0 ? "text-destructive" : ""}`}>
                      {row.quantity}
                    </TableCell>
                    <TableCell className="px-5 text-right">
                      <span className="inline-flex items-center gap-2">
                      {canWrite && <Receive warehouse={selected} product={row.product_id} name={row.name} />}
                      <Button size="sm" variant="ghost" asChild>
                        <Link to={`/movements?product=${row.product_id}`} aria-label={`History of ${row.name}`}><History /> History</Link>
                      </Button>
                      </span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </Card>
      )}
      {selected !== null && (page > 1 || hasNext) && (
        <div className="mt-4 flex items-center gap-3">
          <Button variant="outline" disabled={page === 1} onClick={() => show(selected, page - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button variant="outline" disabled={!hasNext} onClick={() => show(selected, page + 1)}>Next</Button>
        </div>
      )}
    </>
  );
}
