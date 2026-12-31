import { useMutation } from "@tanstack/react-query";
import { SendHorizontal, Sparkles } from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type FormEvent } from "react";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery } from "./session";

type Row = Record<string, string | number | null>;

interface Lasting {
  sku: string;
  name: string;
  on_hand: number;
  sold_per_day: number;
  days_left: number;
  runs_out_on: string | null; // null: more than a year
}

interface Answer {
  answer: string;
  used: { tool: string; rows: Row[] }[];
}

const TITLES: Record<string, string> = {
  products_running_out: "Products running out",
  stock_of_products: "Stock",
  best_sellers: "Best sellers",
  sales_and_deliveries: "Sales and deliveries",
  latest_orders: "Latest orders",
};
const COLUMNS: Record<string, string> = {
  sku: "SKU",
  name: "Product",
  on_hand: "In stock",
  sold_per_day: "Sold a day",
  days_left: "Days left",
  runs_out_on: "Runs out on",
  sold: "Sold",
  period: "Period",
  orders: "Orders",
  sales_amount: "Value",
  pieces_sold: "Pieces sold",
  pieces_received: "Pieces received",
  order: "Order",
  status: "Status",
  created_utc: "Created (UTC)",
};

interface Message {
  role: "user" | "assistant";
  content: string;
  used?: Answer["used"];
}

const IDEAS = ["Which products may run out next week?", "كيف البيع عندي اليوم؟", "Give me an idea to sell more"];

export function AssistantPage() {
  const forecast = useApiQuery<{ items: Lasting[]; can_ask: boolean; needs_code: boolean }>(["forecast"], "/assistant/forecast");
  // Kept while the forecast loads again, so that the conversation does not disappear.
  const [canAsk, setCanAsk] = useState<boolean>();
  const [needsCode, setNeedsCode] = useState(false);
  if (forecast.data && forecast.data.can_ask !== canAsk) setCanAsk(forecast.data.can_ask);
  if (forecast.data && forecast.data.needs_code !== needsCode) setNeedsCode(forecast.data.needs_code);

  return (
    <>
      <PageHeader title="Assistant" description="Ask about your shop, or anything else." />
      {canAsk === true && <Chat needsCode={needsCode} />}
      {canAsk === false && (
        <p className="mb-6 rounded-xl bg-secondary px-4 py-3 text-sm">Questions to the AI are not set up here. The forecast does not need them.</p>
      )}
      <Card>
        <CardContent className="flex flex-col gap-4">
          <div>
            <h2 className="text-xl font-bold">How long your stock lasts</h2>
            <p className="text-sm text-muted-foreground">
              What is left, divided by what sold in a day over the last four weeks. Calculated without AI, the most urgent first.
            </p>
          </div>
          {forecast.isError ? (
            <ErrorMessage error={forecast.error} />
          ) : !forecast.data ? (
            <TableSkeleton />
          ) : forecast.data.items.length === 0 ? (
            <EmptyState icon={Sparkles} title="Nothing sold in the last four weeks" text="A product appears here after its first sale." />
          ) : (
            <Forecast items={forecast.data.items} />
          )}
        </CardContent>
      </Card>
    </>
  );
}

function Forecast({ items }: { items: Lasting[] }) {
  return (
    <Table aria-label="Forecast">
      <TableHeader>
        <TableRow>
          <TableHead>Product</TableHead>
          <TableHead className="text-right">In stock</TableHead>
          <TableHead className="text-right">Sold a day</TableHead>
          <TableHead className="text-right">Days left</TableHead>
          <TableHead>Runs out on</TableHead>
          <TableHead />
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <TableRow key={item.sku}>
            <TableCell><span className="font-semibold">{item.name}</span> <span className="text-sm text-muted-foreground">{item.sku}</span></TableCell>
            <TableCell className="text-right tabular-nums">{item.on_hand}</TableCell>
            <TableCell className="text-right tabular-nums">{item.sold_per_day}</TableCell>
            <TableCell className="text-right tabular-nums">{item.days_left < 10 ? item.days_left : Math.floor(item.days_left)}</TableCell>
            <TableCell>{item.runs_out_on ?? "In more than a year"}</TableCell>
            <TableCell className="text-right">
              {item.days_left <= 7 ? <Badge variant="destructive">Order now</Badge>
                : item.days_left <= 30 ? <Badge className="bg-thread text-[#2b1a00]">Order soon</Badge>
                : <Badge variant="secondary">Enough</Badge>}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

/** The conversation lives in this page only: leaving it, or "New chat", forgets it. */
function Chat({ needsCode }: { needsCode: boolean }) {
  const api = useApi();
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [code, setCode] = useState("");
  const list = useRef<HTMLDivElement>(null);
  const ask = useMutation({
    mutationFn: ({ question, before }: { question: string; before: Message[] }) =>
      api<Answer>("/assistant/questions", {
        method: "POST",
        body: { question, code, history: before.slice(-10).map(({ role, content }) => ({ role, content: content.slice(0, 2000) })) },
      }),
    onSuccess: ({ answer, used }) => setMessages((all) => [...all, { role: "assistant", content: answer, used }]),
    onError: (_, { question, before }) => {
      setMessages(before); // no answer: the question goes back to the box, to be sent again
      setText((typed) => typed || question);
    },
  });
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [messages, ask.isPending, ask.isError]);

  function send(question: string) {
    if (!question.trim() || ask.isPending) return;
    ask.mutate({ question: question.trim(), before: messages });
    setMessages([...messages, { role: "user", content: question.trim() }]);
    setText("");
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    send(text);
  }

  return (
    <section aria-label="Chat" className="mb-6 flex h-[34rem] max-h-[75vh] flex-col overflow-hidden rounded-xl border bg-card">
      <div className="flex items-center gap-3 border-b px-4 py-3">
        <Avatar />
        <div className="flex-1">
          <p className="font-semibold">StockFlow assistant</p>
          <p className="text-sm text-muted-foreground">AI. It can read your stock and sales, and change nothing.</p>
        </div>
        {messages.length > 0 && (
          <Button variant="outline" size="sm" disabled={ask.isPending} onClick={() => { setMessages([]); ask.reset(); }}>New chat</Button>
        )}
      </div>
      <div ref={list} role="log" aria-label="Conversation" className="flex flex-1 flex-col gap-3 overflow-y-auto bg-muted p-4">
        <Bubble role="assistant" content={"Hi! أهلًا 👋\nAsk me anything, in the language you like."} />
        {messages.map((message, i) => <Bubble key={i} {...message} />)}
        {messages.length === 0 && !ask.isError && (
          <div className="flex flex-wrap gap-2 ps-11">
            {IDEAS.map((idea) => (
              <button key={idea} type="button" dir="auto" onClick={() => (needsCode && !code ? setText(idea) : send(idea))}
                className="rounded-full border border-primary bg-card px-3 py-1.5 text-sm font-medium text-primary hover:bg-secondary">
                {idea}
              </button>
            ))}
          </div>
        )}
        {ask.isPending && <Bubble role="assistant" content="Thinking…" />}
        {ask.isError && <ErrorMessage error={ask.error} />}
      </div>
      <form onSubmit={submit} className="flex flex-wrap items-center gap-2 border-t p-3">
        <Input aria-label="Message" dir="auto" autoComplete="off" maxLength={500} placeholder="Type a message"
          value={text} onChange={(e) => setText(e.target.value)} className="h-11 min-w-48 flex-1" />
        {needsCode && (
          // Not type="password": browsers then take the form for a login and put the saved email in the message.
          <Input aria-label="Access code" type="text" required maxLength={100} autoComplete="off" spellCheck={false} placeholder="Access code"
            style={{ WebkitTextSecurity: "disc" } as CSSProperties}
            value={code} onChange={(e) => setCode(e.target.value)} className="h-11 w-36" />
        )}
        <Button aria-label="Send" className="size-11" disabled={ask.isPending || !text.trim()}><SendHorizontal /></Button>
      </form>
      <p className="px-4 pb-3 text-xs text-muted-foreground">
        AI can be wrong. Messages and the numbers they need go to an outside AI service: do not type private information.
      </p>
    </section>
  );
}

function Avatar() {
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-sidebar text-white">
      <Sparkles className="size-4" />
    </span>
  );
}

/** The model's words are shown as plain text, never as HTML or links, with the rows of ours it was given. */
function Bubble({ role, content, used = [] }: Message) {
  if (role === "user") {
    return <p dir="auto" className="max-w-[80%] self-end rounded-2xl rounded-br-sm bg-primary px-4 py-2.5 whitespace-pre-line text-primary-foreground">{content}</p>;
  }
  return (
    <div className="flex max-w-[85%] items-end gap-3 self-start">
      <Avatar />
      <div className="min-w-0 rounded-2xl rounded-bl-sm border bg-card px-4 py-2.5">
        <p dir="auto" className="whitespace-pre-line">{content}</p>
        {used.length > 0 && (
          <details className="mt-2 border-t pt-2 text-sm">
            <summary className="cursor-pointer font-medium text-primary">The numbers it was given</summary>
            {used.map(({ tool, rows }, i) => (
              <div key={i} className="mt-2">
                <p className="font-semibold">{TITLES[tool] ?? tool}</p>
                {rows.length > 0 ? <Rows rows={rows} label={TITLES[tool] ?? tool} /> : <p>No products.</p>}
              </div>
            ))}
          </details>
        )}
      </div>
    </div>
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
        {rows.map((row, i) => (
          <TableRow key={i}>
            {columns.map((name) => (
              <TableCell key={name} className={typeof row[name] === "number" ? "text-right tabular-nums" : ""}>{row[name] ?? "–"}</TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
