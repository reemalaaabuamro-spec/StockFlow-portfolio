import { useMutation, useQueryClient } from "@tanstack/react-query";
import { History, Package, Pencil, Plus, Search } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { ConfirmDelete } from "@/components/ConfirmDelete";
import { EmptyState } from "@/components/EmptyState";
import { NativeSelect } from "@/components/NativeSelect";
import { PageHeader } from "@/components/PageHeader";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey, useSession } from "./session";
import type { Supplier } from "./SuppliersPage";

const PAGE_SIZE = 50;
const TYPING_PAUSE = 300; // ms: one request when the typing stops, not one per letter

interface Product {
  id: number;
  sku: string;
  name: string;
  price: string;
  supplier: { id: number; name: string; deleted: boolean } | null;
}

/** Products, and the stock page that shows their names and prices, are read again after a change. */
function useRefresh() {
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  return () => Promise.all(["products", "stock", "dashboard"].map((key) => queryClient.invalidateQueries({ queryKey: scoped(key) })));
}

function ProductForm({ product, onDone }: { product: Product | null; onDone: () => void }) {
  const api = useApi();
  const refresh = useRefresh();
  const suppliers = useApiQuery<Supplier[]>(["suppliers"], "/suppliers?limit=100");
  const [sku, setSku] = useState(product?.sku ?? "");
  const [name, setName] = useState(product?.name ?? "");
  const [price, setPrice] = useState(product?.price ?? "");
  const [supplier, setSupplier] = useState(product?.supplier ? String(product.supplier.id) : "");

  const save = useMutation({
    mutationFn: () =>
      api(product ? `/products/${product.id}` : "/products", {
        method: product ? "PUT" : "POST", // PUT replaces the whole product, so the form always sends all of it
        body: { sku, name, price, supplier_id: supplier ? Number(supplier) : null },
      }),
    onSuccess: async () => {
      toast.success(product ? `${name} saved` : `${name} added`);
      await refresh();
      onDone();
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  const current = product?.supplier;
  return (
    <Card className="mb-6">
      <CardContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <h2 className="text-xl font-bold">{product ? `Edit ${product.name}` : "New product"}</h2>
          <ErrorMessage error={save.error} />
          <div className="grid gap-4 md:grid-cols-4">
            <div className="flex flex-col gap-2">
              <Label htmlFor="product-sku">SKU</Label>
              <Input id="product-sku" required maxLength={64} value={sku} onChange={(e) => setSku(e.target.value)} className="h-10 font-mono" />
            </div>
            <div className="flex flex-col gap-2 md:col-span-2">
              <Label htmlFor="product-name">Name</Label>
              <Input id="product-name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} className="h-10" />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="product-price">Price</Label>
              <Input id="product-price" required inputMode="decimal" pattern="\d{1,10}(\.\d{1,2})?" title="A number with up to 2 decimals, like 12.50"
                value={price} onChange={(e) => setPrice(e.target.value)} className="h-10 tabular-nums" />
            </div>
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="product-supplier">Supplier (optional)</Label>
            <NativeSelect id="product-supplier" value={supplier} onChange={(e) => setSupplier(e.target.value)}>
              <option value="">No supplier</option>
              {/* A deleted supplier cannot be chosen, but the product keeps it until someone changes it. */}
              {current?.deleted && <option value={current.id}>{current.name} (deleted)</option>}
              {suppliers.data?.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </NativeSelect>
          </div>
          <div className="flex gap-2">
            <Button disabled={save.isPending}>{save.isPending ? "Saving…" : "Save product"}</Button>
            <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function ProductsPage() {
  const api = useApi();
  const refresh = useRefresh();
  const role = useSession().session?.me.role ?? "";
  const canWrite = role === "admin" || role === "manager"; // only tidies the page: the server checks every write
  const [params, setParams] = useSearchParams();
  const page = /^[1-9]\d*$/.test(params.get("page") ?? "") ? Number(params.get("page")) : 1;
  // The search lives in the address, like the page: a refresh or a shared link shows the same list.
  const q = params.get("q") ?? "";
  const [typed, setTyped] = useState(q);
  useEffect(() => {
    const timer = setTimeout(() => {
      if (typed.trim() !== q) setParams(typed.trim() ? { q: typed.trim() } : {}); // a new search starts at page 1
    }, TYPING_PAUSE);
    return () => clearTimeout(timer);
  }, [typed, q, setParams]);
  // One row more than shown: its presence says whether there is a next page.
  const products = useApiQuery<Product[]>(
    ["products", q, page],
    `/products?limit=${PAGE_SIZE + 1}&offset=${(page - 1) * PAGE_SIZE}${q ? `&q=${encodeURIComponent(q)}` : ""}`,
  );
  const [editing, setEditing] = useState<Product | "new" | null>(null);

  const remove = useMutation({
    mutationFn: (product: Product) => api(`/products/${product.id}`, { method: "DELETE" }),
    onSuccess: (_, product) => toast.success(`${product.name} deleted. Old orders keep it.`),
    onError: (error) => toast.error(error.message),
    onSettled: refresh,
  });

  const rows = products.data?.slice(0, PAGE_SIZE);
  const hasNext = (products.data?.length ?? 0) > PAGE_SIZE;
  const show = (next: number) => setParams({ ...(q ? { q } : {}), ...(next === 1 ? {} : { page: String(next) }) });

  return (
    <>
      <PageHeader title="Products" description="What you sell, its price and who supplies it.">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input type="search" aria-label="Search products" placeholder="Search by name or SKU" maxLength={100}
              value={typed} onChange={(e) => setTyped(e.target.value)} className="h-10 w-72 bg-card pl-9" />
          </div>
          {canWrite && editing === null && (
            <Button onClick={() => setEditing("new")}><Plus /> Add product</Button>
          )}
        </div>
      </PageHeader>
      {editing !== null && (
        <ProductForm key={editing === "new" ? "new" : editing.id} product={editing === "new" ? null : editing} onDone={() => setEditing(null)} />
      )}
      <ErrorMessage error={products.error} />
      <Card className="gap-0 overflow-hidden py-0">
        {products.isLoading && <TableSkeleton />}
        {rows?.length === 0 && q && (
          <EmptyState icon={Search} title={`No product matches "${q}"`} text="The search looks inside the name and the SKU." />
        )}
        {rows?.length === 0 && !q && <EmptyState icon={Package} title="No products yet" text="Add a product, or import a CSV file." />}
        {!!rows?.length && (
          <Table className="text-base">
            <TableHeader className="bg-muted">
              <TableRow>
                <TableHead className="px-5">SKU</TableHead>
                <TableHead>Product</TableHead>
                <TableHead className="text-right">Price</TableHead>
                <TableHead>Supplier</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((product) => (
                <TableRow key={product.id}>
                  <TableCell className="px-5 py-3.5 font-mono text-sm text-muted-foreground">{product.sku}</TableCell>
                  <TableCell className="font-semibold">{product.name}</TableCell>
                  <TableCell className="text-right tabular-nums">{product.price}</TableCell>
                  <TableCell>
                    {product.supplier ? (
                      <>
                        {product.supplier.name}
                        {product.supplier.deleted && <span className="text-muted-foreground"> (deleted)</span>}
                      </>
                    ) : (
                      "—"
                    )}
                  </TableCell>
                  <TableCell className="px-5 text-right">
                    <span className="inline-flex gap-1">
                      <Button size="sm" variant="ghost" asChild>
                        <Link to={`/movements?product=${product.id}`} aria-label={`History of ${product.name}`}><History /> History</Link>
                      </Button>
                      {canWrite && (
                        <Button size="sm" variant="ghost" aria-label={`Edit ${product.name}`} onClick={() => setEditing(product)}>
                          <Pencil /> Edit
                        </Button>
                      )}
                      {role === "admin" && (
                        <ConfirmDelete what={product.name} disabled={remove.isPending} onConfirm={() => remove.mutate(product)} />
                      )}
                    </span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      {(page > 1 || hasNext) && (
        <div className="mt-4 flex items-center gap-3">
          <Button variant="outline" disabled={page === 1} onClick={() => show(page - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button variant="outline" disabled={!hasNext} onClick={() => show(page + 1)}>Next</Button>
        </div>
      )}
    </>
  );
}
