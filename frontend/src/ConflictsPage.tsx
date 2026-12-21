import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { StatusBadge, type OrderStatus } from "@/components/StatusBadge";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Time } from "@/components/Time";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey } from "./session";

const PAGE_LIMIT = 100;

/** Why the provider's message and our record disagree (app/payments/webhooks.py). */
const REASONS: Record<string, string> = {
  amount_mismatch: "The provider reports a different amount",
  succeeded_after_failure: "The provider reports success for a payment we recorded as failed",
  declined_after_success: "The provider reports a decline for a payment we recorded as paid",
};

interface Conflict {
  id: number;
  order_id: number;
  order_status: OrderStatus;
  created_by: string;
  reason: string;
  amount: string;
  claimed_outcome: string;
  claimed_amount: string;
  reference: string;
  attempt_status: string;
  webhook_at: string;
  shipment: { status: string; tracking_number: string | null } | null;
  items: { product_id: number; quantity: number; available: number }[];
  closed: { by: string; at: string; note: string } | null;
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}

function CloseForm({ conflict }: { conflict: Conflict }) {
  const [note, setNote] = useState("");
  const api = useApi();
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  const refresh = () =>
    Promise.all(["conflicts", "dashboard"].map((name) => queryClient.invalidateQueries({ queryKey: scoped(name) })));

  const close = useMutation({
    mutationFn: () => api(`/payment-conflicts/${conflict.id}/close`, { method: "POST", body: { note } }),
    onSuccess: async () => {
      toast.success(`Conflict of order #${conflict.order_id} closed`);
      await refresh();
    },
    onError: async (error) => {
      toast.error(error.message); // e.g. 409: another admin closed it first
      await refresh();
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    close.mutate();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2 border-t pt-4">
      <label className="flex flex-col gap-1 font-semibold">
        Note: what did you check or do?
        <textarea
          required
          maxLength={2000}
          rows={2}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          className="rounded-md border border-input bg-card p-3 font-normal outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50"
        />
      </label>
      {/* A note of spaces is refused by the server too; the button only saves the round trip. */}
      <Button className="self-start" disabled={close.isPending || note.trim() === ""}>
        <CheckCircle2 /> {close.isPending ? "Closing…" : "Close conflict"}
      </Button>
    </form>
  );
}

export function ConflictsPage() {
  const [params, setParams] = useSearchParams();
  const all = params.get("show") === "all";
  const conflicts = useApiQuery<Conflict[]>(["conflicts", all], `/payment-conflicts?open_only=${!all}&limit=${PAGE_LIMIT}`);

  return (
    <>
      <PageHeader title="Payment conflicts" description="The provider and our records disagree. A person decides; nothing is changed automatically.">
        <div role="group" aria-label="Which conflicts" className="flex gap-1 rounded-xl bg-secondary p-1">
          {[false, true].map((value) => (
            <Button key={String(value)} size="sm" variant={all === value ? "default" : "ghost"} aria-pressed={all === value}
              onClick={() => setParams(value ? { show: "all" } : {})}>
              {value ? "All" : "Open"}
            </Button>
          ))}
        </div>
      </PageHeader>
      <ErrorMessage error={conflicts.error} />
      {conflicts.isLoading && (
        <Card>
          <TableSkeleton />
        </Card>
      )}
      {conflicts.data?.length === 0 && (
        <Card>
          <EmptyState icon={ShieldCheck} title={all ? "No conflicts" : "No open conflicts"} text="Payments and the provider agree." />
        </Card>
      )}
      <div className="flex flex-col gap-4">
        {conflicts.data?.map((conflict) => (
          <Card key={conflict.id}>
            <CardContent className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-3">
                <Link to={`/orders/${conflict.order_id}`} className="text-xl font-bold text-primary hover:underline">
                  Order #{conflict.order_id}
                </Link>
                <StatusBadge status={conflict.order_status} />
                <span className="ml-auto text-sm text-muted-foreground">
                  <Time value={conflict.webhook_at} />
                </span>
              </div>
              <p className="text-lg font-semibold">{REASONS[conflict.reason] ?? conflict.reason}</p>
              <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <Fact label="Our record">{conflict.attempt_status} · {conflict.amount}</Fact>
                <Fact label="Provider says">{conflict.claimed_outcome} · {conflict.claimed_amount}</Fact>
                <Fact label="Goods">
                  {conflict.shipment ? `${conflict.shipment.status} ${conflict.shipment.tracking_number ?? ""}` : "not shipped"}
                </Fact>
                <Fact label="Ordered by">{conflict.created_by}</Fact>
              </dl>
              <p className="text-sm text-muted-foreground">
                Payment reference <span className="font-mono">{conflict.reference}</span>.{" "}
                {conflict.items.map((i) => `Product ${i.product_id}: ${i.quantity} ordered, ${i.available} in stock now`).join(" · ")}
              </p>
              {conflict.closed ? (
                <div className="rounded-lg bg-muted p-3">
                  <p className="font-semibold">
                    Closed by {conflict.closed.by} · <Time value={conflict.closed.at} />
                  </p>
                  <p>{conflict.closed.note}</p>
                </div>
              ) : (
                <CloseForm conflict={conflict} />
              )}
            </CardContent>
          </Card>
        ))}
      </div>
      {conflicts.data?.length === PAGE_LIMIT && <p className="mt-4">Showing the oldest {PAGE_LIMIT}. Close some to see the rest.</p>}
    </>
  );
}
