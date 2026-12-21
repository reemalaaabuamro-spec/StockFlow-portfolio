import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Truck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { ConfirmDelete } from "@/components/ConfirmDelete";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey, useSession } from "./session";

export interface Supplier {
  id: number;
  name: string;
  email: string | null;
  phone: string | null;
}

function SupplierForm({ supplier, onDone }: { supplier: Supplier | null; onDone: () => void }) {
  const api = useApi();
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  const [name, setName] = useState(supplier?.name ?? "");
  const [email, setEmail] = useState(supplier?.email ?? "");
  const [phone, setPhone] = useState(supplier?.phone ?? "");

  const save = useMutation({
    mutationFn: () =>
      api(supplier ? `/suppliers/${supplier.id}` : "/suppliers", {
        method: supplier ? "PUT" : "POST",
        body: { name, email: email.trim() || null, phone: phone.trim() || null },
      }),
    onSuccess: async () => {
      toast.success(supplier ? `${name} saved` : `${name} added`);
      await Promise.all(["suppliers", "products"].map((key) => queryClient.invalidateQueries({ queryKey: scoped(key) })));
      onDone();
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <Card className="mb-6">
      <CardContent>
        <form onSubmit={submit} className="flex flex-col gap-4">
          <h2 className="text-xl font-bold">{supplier ? `Edit ${supplier.name}` : "New supplier"}</h2>
          <ErrorMessage error={save.error} />
          <div className="grid gap-4 md:grid-cols-3">
            <div className="flex flex-col gap-2">
              <Label htmlFor="supplier-name">Name</Label>
              <Input id="supplier-name" required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} className="h-10" />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="supplier-email">Email (optional)</Label>
              <Input id="supplier-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} className="h-10" />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="supplier-phone">Phone (optional)</Label>
              <Input id="supplier-phone" maxLength={40} value={phone} onChange={(e) => setPhone(e.target.value)} className="h-10" />
            </div>
          </div>
          <div className="flex gap-2">
            <Button disabled={save.isPending}>{save.isPending ? "Saving…" : "Save supplier"}</Button>
            <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

export function SuppliersPage() {
  const api = useApi();
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  // Only tidies the page: every write is checked by the server again.
  const canWrite = ["admin", "manager"].includes(useSession().session?.me.role ?? "");
  const suppliers = useApiQuery<Supplier[]>(["suppliers"], "/suppliers?limit=100");
  const [editing, setEditing] = useState<Supplier | "new" | null>(null);

  const remove = useMutation({
    mutationFn: (supplier: Supplier) => api(`/suppliers/${supplier.id}`, { method: "DELETE" }),
    onSuccess: (_, supplier) => toast.success(`${supplier.name} deleted. Its products keep the name.`),
    onError: (error) => toast.error(error.message),
    onSettled: () => Promise.all(["suppliers", "products"].map((key) => queryClient.invalidateQueries({ queryKey: scoped(key) }))),
  });

  return (
    <>
      <PageHeader title="Suppliers" description="Who you buy from. A product may name one.">
        {canWrite && editing === null && (
          <Button onClick={() => setEditing("new")}><Plus /> Add supplier</Button>
        )}
      </PageHeader>
      {editing !== null && (
        <SupplierForm key={editing === "new" ? "new" : editing.id} supplier={editing === "new" ? null : editing} onDone={() => setEditing(null)} />
      )}
      <ErrorMessage error={suppliers.error} />
      <Card className="gap-0 overflow-hidden py-0">
        {suppliers.isLoading && <TableSkeleton />}
        {suppliers.data?.length === 0 && (
          <EmptyState icon={Truck} title="No suppliers yet" text="Add one, then choose it on a product." />
        )}
        {!!suppliers.data?.length && (
          <Table className="text-base">
            <TableHeader className="bg-muted">
              <TableRow>
                <TableHead className="px-5">Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Phone</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {suppliers.data.map((supplier) => (
                <TableRow key={supplier.id}>
                  <TableCell className="px-5 py-3.5 font-semibold">{supplier.name}</TableCell>
                  <TableCell>{supplier.email ?? "—"}</TableCell>
                  <TableCell className="tabular-nums">{supplier.phone ?? "—"}</TableCell>
                  <TableCell className="px-5 text-right">
                    {canWrite && (
                      <span className="inline-flex gap-1">
                        <Button size="sm" variant="ghost" aria-label={`Edit ${supplier.name}`} onClick={() => setEditing(supplier)}>
                          <Pencil /> Edit
                        </Button>
                        <ConfirmDelete what={supplier.name} disabled={remove.isPending} onConfirm={() => remove.mutate(supplier)} />
                      </span>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      {suppliers.data?.length === 100 && <p className="mt-4">Showing the first 100.</p>}
    </>
  );
}
