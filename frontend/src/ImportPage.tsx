import { useMutation } from "@tanstack/react-query";
import { Download, Upload, X } from "lucide-react";
import { useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { checkHeader, fileSize, REQUIRED_COLUMNS } from "./lib/csvHeader";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useSession } from "./session";

const PREVIEW = 20;

interface Job {
  id: number;
  filename: string;
  status: "queued" | "running" | "completed" | "failed";
  progress_percent: number;
  rows_done: number;
  total_rows: number | null;
  created: number;
  updated: number;
  unchanged: number;
  rejected: number;
  error_message: string | null;
}

interface RowError {
  line_number: number;
  sku: string | null;
  name: string | null;
  price: string | null;
  reason: string;
}

const finished = (job: Job | undefined) => job?.status === "completed" || job?.status === "failed";

function UploadForm({ onStarted }: { onStarted: (id: number) => void }) {
  const api = useApi();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  // null: header not read yet (or cannot tell). The server checks again: this only saves a useless upload.
  const [missing, setMissing] = useState<string[] | null>(null);
  const [checking, setChecking] = useState(false);
  const chosen = useRef<File | null>(null); // the answer of an earlier file's check must not mark a later one
  const upload = useMutation({
    mutationFn: (chosen: File) => {
      const form = new FormData();
      form.append("file", chosen);
      return api<Job>("/imports", { method: "POST", body: form });
    },
    onSuccess: (job) => onStarted(job.id),
  });

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const next = event.target.files?.[0] ?? null;
    chosen.current = next;
    setFile(next);
    setMissing(null);
    upload.reset();
    if (!next) return;
    setChecking(true);
    const result = await checkHeader(next).catch(() => null);
    if (chosen.current !== next) return;
    setMissing(result);
    setChecking(false);
  }

  function remove() {
    chosen.current = null;
    setFile(null);
    setMissing(null);
    setChecking(false);
    upload.reset();
    // Without this the input keeps the file, and choosing the same one again fires no change.
    if (input.current) input.current.value = "";
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    // The button is disabled while the header is read or wrong, and a form with a disabled button is not sent.
    if (file) upload.mutate(file);
  }

  const wrongHeader = (missing?.length ?? 0) > 0;
  return (
    <Card>
      <CardContent className="flex flex-col gap-3">
        <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 font-semibold">
            CSV file with the columns sku, name, price
            <input
              ref={input}
              type="file"
              accept=".csv"
              onChange={choose}
              className="rounded-md border border-input bg-card p-2 font-normal file:mr-3 file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-1 file:font-semibold"
            />
          </label>
          <Button size="lg" disabled={!file || checking || wrongHeader || upload.isPending}>
            <Upload /> {upload.isPending ? "Uploading…" : "Upload"}
          </Button>
        </form>
        {file && (
          <p className="flex items-center gap-2 text-sm">
            <span className="font-semibold">{file.name}</span>
            <span className="text-muted-foreground">{fileSize(file.size)}</span>
            <Button type="button" variant="ghost" size="sm" onClick={remove} aria-label={`Remove ${file.name}`} disabled={upload.isPending}>
              <X />
            </Button>
          </p>
        )}
        {wrongHeader && (
          <p role="alert" className="rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">
            The first line of this file has no column {missing!.join(", ")}. It must name the columns{" "}
            {REQUIRED_COLUMNS.join(", ")} exactly (lower case, separated by commas).
          </p>
        )}
        <ErrorMessage error={upload.error} />
      </CardContent>
    </Card>
  );
}

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex-1 px-4 py-3">
      <p className="text-sm font-semibold text-muted-foreground">{label}</p>
      <p className="text-2xl font-extrabold tabular-nums">{value}</p>
    </div>
  );
}

function JobStatus({ id }: { id: number }) {
  const api = useApi();
  const job = useApiQuery<Job>(["import", id], `/imports/${id}`, {
    refetchInterval: (data) => (finished(data) ? false : 1000),
  });
  const data = job.data;
  // Read once the job has ended: until then rows are still being added.
  const errors = useApiQuery<RowError[]>(["import-errors", id], `/imports/${id}/errors?limit=${PREVIEW}`, {
    enabled: finished(data) && (data?.rejected ?? 0) > 0,
  });

  async function download() {
    try {
      // A plain link would send the cookie but not X-Expected-User (refused), so the file is fetched and then saved.
      const blob = await api<Blob>(`/imports/${id}/errors.csv`, { blob: true });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = `import-${id}-errors.csv`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000); // the browser is still reading it
    } catch (failure) {
      toast.error((failure as Error).message);
    }
  }

  if (!data) return <ErrorMessage error={job.error} />;
  const bar = data.status === "failed" ? "bg-destructive" : "bg-primary";
  return (
    <Card className="gap-4">
      <CardContent className="flex flex-col gap-4">
        <p className="text-lg font-bold">
          Import #{data.id}: {data.filename} <span className="font-normal text-muted-foreground">({data.status})</span>
        </p>
        <ErrorMessage error={job.error} />
        <div role="progressbar" aria-valuenow={data.progress_percent} aria-valuemin={0} aria-valuemax={100} className="h-4 overflow-hidden rounded-full bg-secondary">
          <div className={`h-full transition-all duration-700 ${bar}`} style={{ width: `${data.progress_percent}%` }} />
        </div>
        <p className="tabular-nums">
          {data.progress_percent}% · {data.rows_done} of {data.total_rows ?? "?"} rows
        </p>
        {data.error_message && <ErrorMessage error={{ message: data.error_message }} />}
        <div className="flex divide-x rounded-lg border">
          <Count label="Created" value={data.created} />
          <Count label="Updated" value={data.updated} />
          <Count label="Unchanged" value={data.unchanged} />
          <Count label="Rejected" value={data.rejected} />
        </div>
        {data.rejected > 0 && finished(data) && (
          <>
            <Button variant="outline" className="self-start" onClick={() => void download()}>
              <Download /> Download rejected rows
            </Button>
            <ErrorMessage error={errors.error} />
            <Table>
              <TableHeader className="bg-muted">
                <TableRow>
                  <TableHead>Line</TableHead>
                  <TableHead>SKU</TableHead>
                  <TableHead>Name</TableHead>
                  <TableHead>Price</TableHead>
                  <TableHead>Reason</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {errors.data?.map((row) => (
                  <TableRow key={row.line_number}>
                    <TableCell>{row.line_number}</TableCell>
                    <TableCell>{row.sku}</TableCell>
                    <TableCell>{row.name}</TableCell>
                    <TableCell>{row.price}</TableCell>
                    <TableCell className="whitespace-normal">{row.reason}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {data.rejected > PREVIEW && <p>The first {PREVIEW} are shown; the file holds all of them.</p>}
          </>
        )}
      </CardContent>
    </Card>
  );
}

export function ImportPage() {
  const { session } = useSession();
  const [params, setParams] = useSearchParams();
  const job = params.get("job");
  const id = job && /^[1-9]\d*$/.test(job) ? Number(job) : null;

  return (
    <>
      <PageHeader title="Import products" description="Upload a CSV file; a background worker adds and updates products." />
      <div className="flex max-w-3xl flex-col gap-4">
        {session?.me.role === "employee" ? (
          <p>Uploading is for admins and managers.</p>
        ) : (
          <UploadForm onStarted={(started) => setParams({ job: String(started) })} />
        )}
        {/* The job number lives in the address: the API has no list of past imports. */}
        {id !== null && <JobStatus id={id} />}
      </div>
    </>
  );
}
