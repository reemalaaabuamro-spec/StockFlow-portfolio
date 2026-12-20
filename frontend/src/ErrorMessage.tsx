import { CircleAlert } from "lucide-react";

export function ErrorMessage({ error }: { error: { message: string } | null }) {
  return error ? (
    <p role="alert" className="my-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 font-medium text-destructive">
      <CircleAlert className="size-5 shrink-0" />{error.message}
    </p>
  ) : null;
}
