import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDelete } from "@/components/ConfirmDelete";
import { NativeSelect } from "@/components/NativeSelect";
import { TableSkeleton } from "@/components/TableSkeleton";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorMessage } from "./ErrorMessage";
import { useApi, useApiQuery, useScopedKey, useSession, type Me } from "./session";

const PAGE_SIZE = 50;

interface Member {
  id: number;
  name: string;
  email: string;
  role: Me["role"];
}

/** Who is in the company. One's own row has no buttons: the server allows it (while another admin remains), but
 *  losing one's own access by a slip of the mouse is worse than asking a colleague. */
export function Members() {
  const api = useApi();
  const me = useSession().session?.me.id;
  const scoped = useScopedKey();
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  // One row more than shown: its presence says whether there is a next page.
  const members = useApiQuery<Member[]>(["members", page], `/members?limit=${PAGE_SIZE + 1}&offset=${(page - 1) * PAGE_SIZE}`);
  const refresh = () => queryClient.invalidateQueries({ queryKey: scoped("members") });

  const change = useMutation({
    mutationFn: ({ member, role }: { member: Member; role: Me["role"] }) =>
      api(`/members/${member.id}`, { method: "PUT", body: { role } }),
    onSuccess: (_, { member, role }) => toast.success(`${member.name} is now ${role}`),
    onError: (error) => toast.error(error.message),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (member: Member) => api(`/members/${member.id}`, { method: "DELETE" }),
    onSuccess: (_, member) => toast.success(`${member.name} removed. Their orders stay.`),
    onError: (error) => toast.error(error.message),
    onSettled: refresh,
  });
  const busy = change.isPending || remove.isPending;

  return (
    <section className="mb-8">
      <h2 className="mb-3 text-xl font-bold">Members</h2>
      <ErrorMessage error={members.error} />
      <Card className="gap-0 overflow-hidden py-0">
        {members.isLoading && <TableSkeleton />}
        {members.data && (
          <Table>
            <TableHeader className="bg-muted">
              <TableRow>
                <TableHead className="px-5">Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Role</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {members.data.slice(0, PAGE_SIZE).map((member) => (
                <TableRow key={member.id}>
                  <TableCell className="px-5 py-3 font-semibold">
                    {member.name} {member.id === me && <span className="font-normal text-muted-foreground">(you)</span>}
                  </TableCell>
                  <TableCell>{member.email}</TableCell>
                  <TableCell className="capitalize">
                    {member.id === me ? member.role : (
                      <NativeSelect aria-label={`Role of ${member.name}`} value={member.role} disabled={busy}
                        onChange={(e) => change.mutate({ member, role: e.target.value as Me["role"] })}>
                        <option value="employee">Employee</option>
                        <option value="manager">Manager</option>
                        <option value="admin">Admin</option>
                      </NativeSelect>
                    )}
                  </TableCell>
                  <TableCell className="px-5 text-right">
                    {member.id !== me && <ConfirmDelete what={member.name} verb="Remove" disabled={busy} onConfirm={() => remove.mutate(member)} />}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      {(page > 1 || (members.data?.length ?? 0) > PAGE_SIZE) && (
        <div className="mt-4 flex items-center gap-3">
          <Button variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <span>Page {page}</span>
          <Button variant="outline" disabled={(members.data?.length ?? 0) <= PAGE_SIZE} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
    </section>
  );
}
