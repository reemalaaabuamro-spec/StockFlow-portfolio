import { useMutation } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useState, type CSSProperties, type FormEvent } from "react";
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
import { useApi, useApiQuery } from "./session";

type Row = Record<string, string | number>;

interface Answer {
  answer: string;
  used: { tool: string; rows: Row[] }[];
}

const TITLES: Record<string, string> = {
  products_running_out: "Products running out",
  stock_of_products: "Stock",
  best_sellers: "Best sellers",
};
const COLUMNS: Record<string, string> = {
  sku: "SKU",
  name: "Product",
  on_hand: "In stock",
  sold_per_day: "Sold a day",
  days_left: "Days left",
  runs_out_on: "Runs out on",
  sold: "Sold",
};

export function AssistantPage() {
  const api = useApi();
  const [days, setDays] = useState("7");
  const [question, setQuestion] = useState("");
  const [code, setCode] = useState("");
  const forecast = useApiQuery<{ items: Row[]; can_ask: boolean; needs_code: boolean }>(["forecast", days], `/assistant/forecast?within_days=${days}`);
  const ask = useMutation({ mutationFn: () => api<Answer>("/assistant/questions", { method: "POST", body: { question, code } }) });
  // Kept while another period loads, so that the form does not disappear.
  const [canAsk, setCanAsk] = useState<boolean>();
  const [needsCode, setNeedsCode] = useState(false);
  if (forecast.data && forecast.data.can_ask !== canAsk) setCanAsk(forecast.data.can_ask);
  if (forecast.data && forecast.data.needs_code !== needsCode) setNeedsCode(forecast.data.needs_code);

  function submit(event: FormEvent) {
    event.preventDefault();
    ask.mutate();
  }

  return (
    <>
      <PageHeader title="Assistant" description="What may run out, calculated from your stock and the sales of the last four weeks." />
      {canAsk === true && (
        <Card className="mb-6">
          <CardContent className="flex flex-col gap-4">
            <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
              <div className="flex min-w-64 flex-1 flex-col gap-2">
                <Label htmlFor="question">Ask about stock and sales</Label>
                <Input id="question" autoComplete="off" required minLength={3} maxLength={500} placeholder="Which products may run out next week?"
                  value={question} onChange={(e) => setQuestion(e.target.value)} className="h-10" />
              </div>
              {needsCode && (
                <div className="flex w-40 flex-col gap-2">
                  <Label htmlFor="code">Access code</Label>
                  {/* Not type="password": browsers then take the form for a login and put the saved email in the question. */}
                  <Input id="code" type="text" required maxLength={100} autoComplete="off" spellCheck={false}
                    style={{ WebkitTextSecurity: "disc" } as CSSProperties}
                    value={code} onChange={(e) => setCode(e.target.value)} className="h-10" />
                </div>
              )}
              <Button className="h-10" disabled={ask.isPending}>
                <Sparkles /> {ask.isPending ? "Thinking…" : "Ask"}
              </Button>
            </form>
            <p className="text-sm text-muted-foreground">
              Your question and the numbers it needs go to an outside AI service. Do not type private information.
              {needsCode && " On this demo, asking needs an access code from the owner."}
            </p>
            {ask.isError && <ErrorMessage error={ask.error} />}
            {ask.data && !ask.isPending && <Reply {...ask.data} />}
          </CardContent>
        </Card>
      )}
      {canAsk === false && (
        <p className="mb-6 rounded-xl bg-secondary px-4 py-3 text-sm">Questions to the AI are not set up here. The forecast does not need them.</p>
      )}
      <Card>
        <CardContent className="flex flex-col gap-4">
          <div className="flex items-center gap-3">
            <Label htmlFor="days">Runs out within</Label>
            <NativeSelect id="days" value={days} onChange={(e) => setDays(e.target.value)}>
              <option value="7">7 days</option>
              <option value="14">14 days</option>
              <option value="30">30 days</option>
              <option value="90">90 days</option>
            </NativeSelect>
          </div>
          {forecast.isError ? (
            <ErrorMessage error={forecast.error} />
          ) : !forecast.data ? (
            <TableSkeleton />
          ) : forecast.data.items.length === 0 ? (
            <EmptyState icon={Sparkles} title="Nothing runs out in this time" text="Products that were not sold in the last four weeks are not counted." />
          ) : (
            <Rows rows={forecast.data.items} label="Forecast" />
          )}
        </CardContent>
      </Card>
    </>
  );
}

/** The model's words are shown as plain text, never as HTML or links, beside the rows of ours it was given. */
function Reply({ answer, used }: Answer) {
  return (
    <section aria-label="Answer" className="flex flex-col gap-4 border-t pt-4">
      <p dir="auto" className="whitespace-pre-line">{answer}</p>
      <p className="text-sm text-muted-foreground">
        {used.length > 0 ? "Written by AI. Compare it with the numbers it was given:" : "Written by AI, without looking at your data."}
      </p>
      {used.map(({ tool, rows }, i) => (
        <div key={i}>
          <p className="mb-1 font-semibold">{TITLES[tool] ?? tool}</p>
          {rows.length > 0 ? <Rows rows={rows} label={TITLES[tool] ?? tool} /> : <p className="text-sm">No products.</p>}
        </div>
      ))}
    </section>
  );
}

function Rows({ rows, label }: { rows: Row[]; label: string }) {
  const columns = Object.keys(rows[0]!);
  return (
    <Table aria-label={label}>
      <TableHeader>
        <TableRow>
          {columns.map((name) => (
            <TableHead key={name} className={typeof rows[0]![name] === "number" ? "text-right" : ""}>{COLUMNS[name] ?? name}</TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.sku}>
            {columns.map((name) => (
              <TableCell key={name} className={typeof row[name] === "number" ? "text-right tabular-nums" : ""}>{row[name]}</TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
