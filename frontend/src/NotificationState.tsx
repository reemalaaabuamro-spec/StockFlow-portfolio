import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi, useSession } from "./session";

export type Notification = "pending" | "sent" | "failed" | null;

const TEXT = {
  pending: "Customer notification: on its way",
  sent: "Customer notified",
  failed: "The customer was not notified: every try failed.",
};

/** Was the customer told that the order shipped? The worker gives up after about a day (ADR 0009). */
export function NotificationState({ order, state, onRetried }: { order: number; state: Notification; onRetried: () => void }) {
  const api = useApi();
  const admin = useSession().session?.me.role === "admin"; // only tidies the page: the server checks
  const [note, setNote] = useState("");
  const retry = useMutation({
    mutationFn: () => api(`/orders/${order}/notification/retry`, { method: "POST", body: { note } }),
    onSuccess: () => {
      toast.success("The notification will be sent again");
      setNote("");
    },
    onError: (error) => toast.error(error.message),
    onSettled: onRetried,
  });

  if (state === null) return null;
  if (state !== "failed") return <p className="text-sm text-muted-foreground">{TEXT[state]}</p>;
  return (
    <div role="alert" className="flex flex-col gap-3 rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">
      <p className="font-semibold">{TEXT.failed}</p>
      {admin ? (
        <form onSubmit={(event) => { event.preventDefault(); retry.mutate(); }} className="flex flex-wrap gap-2">
          <Input required maxLength={2000} aria-label="Note" placeholder="What was fixed? (kept in the audit log)" value={note}
            onChange={(e) => setNote(e.target.value)} className="h-10 max-w-md flex-1 bg-card" />
          <Button className="h-10" disabled={retry.isPending}>Send again</Button>
        </form>
      ) : (
        <p>An admin can send it again.</p>
      )}
    </div>
  );
}
