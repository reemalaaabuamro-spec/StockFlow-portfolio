import { Plus, RotateCw, Send, Trash2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { NativeSelect } from "@/components/NativeSelect";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { ErrorMessage } from "./ErrorMessage";
import { usePendingOrder, type OrderBody } from "./pendingOrder";
import { useApiQuery } from "./session";

/** What the simulated payment provider does with each token (app/payments/fake_provider.py). */
const TOKENS = [
  ["tok_ok", "Payment succeeds"],
  ["tok_decline", "Card is declined"],
  ["tok_charge_then_timeout", "Charged, but the answer is slow"],
  ["tok_charge_then_503", "Charged, but the provider says it is down"],
  ["tok_503_once", "Provider is down once"],
  ["tok_timeout_no_charge", "Request is lost, nothing charged"],
  ["tok_503", "Provider stays down (can pause all orders)"],
];

interface Warehouse {
  id: number;
  name: string;
}
interface StockRow {
  product_id: number;
  name: string;
  sku: string;
  price: string;
  quantity: number;
}
interface Line {
  product: string;
  quantity: string;
}

const EMPTY_LINE: Line = { product: "", quantity: "1" };

export function NewOrderPage() {
  const navigate = useNavigate();
  const { pending, refusal, send } = usePendingOrder();
  const locked = pending !== null;

  const [chosenWarehouse, setWarehouse] = useState<number | null>(null);
  const [token, setToken] = useState("tok_ok");
  const [lines, setLines] = useState<Line[]>([EMPTY_LINE]);

  // While an order is pending the form shows what was sent, not what was typed.
  const warehouses = useApiQuery<Warehouse[]>(["warehouses"], "/warehouses");
  const warehouse = pending?.body.warehouse_id ?? chosenWarehouse ?? warehouses.data?.[0]?.id ?? null;
  const stock = useApiQuery<StockRow[]>(["order-products", warehouse], `/warehouses/${warehouse}/stock?limit=100`, {
    enabled: warehouse !== null,
  });
  const shown: Line[] = pending
    ? pending.body.items.map((i) => ({ product: String(i.product_id), quantity: String(i.quantity) }))
    : lines;
  const change = (index: number, part: Partial<Line>) => setLines(lines.map((l, i) => (i === index ? { ...l, ...part } : l)));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (warehouse === null) return;
    const body: OrderBody = {
      warehouse_id: warehouse,
      payment_token: token,
      items: lines.map((l) => ({ product_id: Number(l.product), quantity: Number(l.quantity) })),
    };
    const id = await send(body);
    if (id !== null) {
      toast.success(`Order #${id} created`);
      navigate(`/orders/${id}`);
    }
  }

  return (
    <>
      <PageHeader title="New order" description="Stock is reserved at once; payment follows." />
      {pending?.error && (
        <div role="alert" className="mb-4 max-w-3xl rounded-xl border border-[#e9b949] bg-[#fdf0d0] p-4 text-[#7c5008]">
          <p className="font-bold">We do not know yet if this order was created.</p>
          <p>{pending.error.message}</p>
          <p>Send it again: the same order with the same key is never created twice. The form stays locked until we know.</p>
        </div>
      )}
      <ErrorMessage error={refusal} />
      <ErrorMessage error={warehouses.error ?? stock.error} />

      <Card className="max-w-3xl">
        <CardContent>
          <form onSubmit={submit} className="flex flex-col gap-5">
            <fieldset disabled={locked} className="flex flex-col gap-5">
              <label className="flex flex-col gap-1 font-semibold">
                Warehouse
                <NativeSelect
                  value={warehouse ?? ""}
                  onChange={(e) => {
                    setWarehouse(Number(e.target.value));
                    setLines([EMPTY_LINE]);
                  }}
                >
                  {warehouses.data?.map((w) => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </NativeSelect>
              </label>

              <div className="flex flex-col gap-2">
                <p className="font-semibold">Products</p>
                {shown.map((line, index) => (
                  <div key={index} className="flex items-center gap-2">
                    <div className="flex flex-1 flex-col">
                      <NativeSelect required aria-label={`Product ${index + 1}`} value={line.product}
                        onChange={(e) => change(index, { product: e.target.value })}>
                        <option value="">Choose a product</option>
                        {stock.data?.map((p) => (
                          <option key={p.product_id} value={p.product_id}
                            disabled={shown.some((l, i) => i !== index && l.product === String(p.product_id))}>
                            {p.name} ({p.sku}) · {p.price} · {p.quantity} in stock
                          </option>
                        ))}
                      </NativeSelect>
                    </div>
                    <Input type="number" required min={1} max={10000} aria-label={`Quantity ${index + 1}`} className="h-10 w-24"
                      value={line.quantity} onChange={(e) => change(index, { quantity: e.target.value })} />
                    <Button type="button" variant="ghost" size="icon" aria-label={`Remove product ${index + 1}`}
                      disabled={shown.length === 1} onClick={() => setLines(lines.filter((_, i) => i !== index))}>
                      <Trash2 />
                    </Button>
                  </div>
                ))}
                <Button type="button" variant="outline" size="sm" className="self-start" onClick={() => setLines([...lines, EMPTY_LINE])}>
                  <Plus /> Add product
                </Button>
              </div>

              <label className="flex flex-col gap-1 font-semibold">
                Test payment
                <NativeSelect value={pending?.body.payment_token ?? token} onChange={(e) => setToken(e.target.value)}>
                  {TOKENS.map(([value, label]) => (
                    <option key={value} value={value}>{label} ({value})</option>
                  ))}
                </NativeSelect>
              </label>
            </fieldset>

            {/* Outside the fieldset: a locked order can still be sent again. */}
            <Button size="lg" className="self-start" disabled={pending?.sending || warehouse === null}>
              {pending?.sending ? "Sending…" : locked ? <><RotateCw /> Send the same order again</> : <><Send /> Create order</>}
            </Button>
          </form>
        </CardContent>
      </Card>
    </>
  );
}
