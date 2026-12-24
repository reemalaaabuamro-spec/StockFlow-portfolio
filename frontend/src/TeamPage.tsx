import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, MailPlus, UserPlus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { EmptyState } from "@/components/EmptyState";
import { NativeSelect } from "@/components/NativeSelect";
import { PageHeader } from "@/components/PageHeader";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Time } from "@/components/Time";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Me } from "./session";
import { useApi, useApiQuery, useScopedKey } from "./session";
import { ErrorMessage } from "./ErrorMessage";
import { Members } from "./Members";

const PAGE_LIMIT = 100;

interface Invitation {
  id: number;
  email: string;
  role: Me["role"];
  created_at: string;
  expires_at: string;
}

export function TeamPage() {
  const api = useApi();
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  const invitations = useApiQuery<Invitation[]>(["invitations"], `/invitations?limit=${PAGE_LIMIT}`);
  const refresh = () => queryClient.invalidateQueries({ queryKey: scoped("invitations") });

  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Me["role"]>("employee"); // the least powerful unless chosen

  const invite = useMutation({
    mutationFn: () => api<Invitation & { code: string; emailed: boolean }>("/invitations", { method: "POST", body: { email, role } }),
    onSuccess: async () => {
      setEmail("");
      await refresh();
    },
  });
  const revoke = useMutation({
    mutationFn: (invitation: Invitation) => api(`/invitations/${invitation.id}`, { method: "DELETE" }),
    onSuccess: (_, invitation) => {
      toast.success(`Invitation for ${invitation.email} revoked`);
      if (invite.data?.id === invitation.id) invite.reset(); // its link no longer works
    },
    onError: (error) => toast.error(error.message), // e.g. 409: accepted a moment ago
    onSettled: refresh,
  });

  // The code is in the answer to the invitation only; the server keeps just its hash.
  const link = invite.data && `${window.location.origin}/join#code=${invite.data.code}`;

  function submit(event: FormEvent) {
    event.preventDefault();
    invite.mutate();
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(link!);
      toast.success("Link copied");
    } catch {
      toast.error("Could not copy. Select the link and copy it yourself.");
    }
  }

  return (
    <>
      <PageHeader title="Team" description="Who is in your company, what they may do, and who is invited." />
      <Card className="mb-6">
        <CardContent className="flex flex-col gap-4">
          <form onSubmit={submit} className="flex flex-wrap items-end gap-3">
            <div className="flex min-w-64 flex-1 flex-col gap-2">
              <Label htmlFor="invite-email">Email</Label>
              <Input id="invite-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="h-10" />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="invite-role">Role</Label>
              <NativeSelect id="invite-role" value={role} onChange={(e) => setRole(e.target.value as Me["role"])}>
                <option value="employee">Employee: creates orders</option>
                <option value="manager">Manager: also products and imports</option>
                <option value="admin">Admin: everything, including invitations</option>
              </NativeSelect>
            </div>
            <Button className="h-10" disabled={invite.isPending}>
              <UserPlus /> {invite.isPending ? "Inviting…" : "Create invitation"}
            </Button>
          </form>
          <ErrorMessage error={invite.error} />
          {link && (
            <div role="status" className="flex flex-col gap-2 rounded-xl bg-muted p-4">
              <p className="font-semibold">
                {invite.data!.emailed
                  ? `We emailed ${invite.data!.email}. The link is also here, shown only now: it works once, for three days.`
                  : `No email was sent. Send this link to ${invite.data!.email}. It is shown only now, works once, for three days.`}
              </p>
              <div className="flex gap-2">
                <Input readOnly aria-label="Invitation link" value={link} onFocus={(e) => e.target.select()} className="h-10 bg-card font-mono" />
                <Button type="button" variant="outline" className="h-10" onClick={() => void copy()}>
                  <Copy /> Copy
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      <Members />

      <h2 className="mb-3 text-xl font-bold">Open invitations</h2>
      <ErrorMessage error={invitations.error} />
      <Card>
        {invitations.isLoading && <TableSkeleton />}
        {invitations.data?.length === 0 && (
          <EmptyState icon={MailPlus} title="No open invitations" text="An invitation leaves this list when it is used, revoked or expired." />
        )}
        {!!invitations.data?.length && (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Created</TableHead>
                <TableHead>Expires</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {invitations.data.map((invitation) => (
                <TableRow key={invitation.id}>
                  <TableCell className="font-semibold">{invitation.email}</TableCell>
                  <TableCell className="capitalize">{invitation.role}</TableCell>
                  <TableCell><Time value={invitation.created_at} /></TableCell>
                  <TableCell><Time value={invitation.expires_at} /></TableCell>
                  <TableCell className="text-right">
                    <Button size="sm" variant="outline" disabled={revoke.isPending}
                      aria-label={`Revoke invitation for ${invitation.email}`} onClick={() => revoke.mutate(invitation)}>
                      Revoke
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      {invitations.data?.length === PAGE_LIMIT && <p className="mt-4">Showing the oldest {PAGE_LIMIT}.</p>}
    </>
  );
}
