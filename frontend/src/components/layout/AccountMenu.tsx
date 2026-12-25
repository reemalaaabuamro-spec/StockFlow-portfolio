import { Building2, ChevronDown, LogOut, Plus } from "lucide-react";
import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi, useSession } from "@/session";

/** The companies of this person, a new one, and logging out on every device. */
export function AccountMenu() {
  const { session, busy, switchCompany, logout } = useSession();
  const api = useApi();
  const navigate = useNavigate();
  const menu = useRef<HTMLDetailsElement>(null);
  const [name, setName] = useState("");
  const [working, setWorking] = useState(false);
  if (!session) return null;
  const { organization, companies = [] } = session.me;

  /** One thing at a time; what fails is said, and the menu stays as it was. */
  async function run(work: () => Promise<void>) {
    setWorking(true);
    try {
      await work();
    } catch (failure) {
      toast.error((failure as Error).message);
    } finally {
      setWorking(false);
    }
  }

  async function enter(company: { id: number; name: string }) {
    menu.current?.removeAttribute("open");
    navigate("/orders"); // an address such as /orders/7 belongs to the company being left
    await switchCompany(company.id);
    toast.success(`Now in ${company.name}`);
  }

  function create(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      const made = await api<{ id: number; name: string }>("/companies", { method: "POST", body: { name } });
      setName("");
      await enter(made);
    });
  }

  const off = busy || working;
  return (
    <details ref={menu} className="relative">
      <summary className="flex h-8 cursor-pointer list-none items-center gap-1.5 rounded-lg border bg-card px-3 text-sm font-medium hover:bg-secondary">
        <Building2 className="size-4" /> Companies <ChevronDown className="size-4" />
      </summary>
      <div className="absolute right-0 z-20 mt-2 flex w-72 flex-col gap-1 rounded-xl border bg-card p-3 shadow-lg">
        {companies.map((company) => (
          <Button key={company.id} variant={company.id === organization.id ? "secondary" : "ghost"} className="h-auto justify-between py-2"
            aria-current={company.id === organization.id} disabled={off || company.id === organization.id}
            onClick={() => void run(() => enter(company))}>
            <span className="truncate">{company.name}</span>
            <span className="text-xs text-muted-foreground capitalize">{company.role}</span>
          </Button>
        ))}
        <form onSubmit={create} className="mt-2 flex gap-2 border-t pt-3">
          <Input required maxLength={200} aria-label="New company name" placeholder="New company" value={name}
            onChange={(e) => setName(e.target.value)} className="h-9" />
          <Button variant="outline" className="h-9" disabled={off} aria-label="Create company"><Plus /></Button>
        </form>
        <Button variant="ghost" className="mt-2 justify-start border-t pt-3" disabled={off}
          onClick={() => void run(async () => {
            await api("/auth/logout-everywhere", { method: "POST" });
            logout("You are logged out on every device.");
          })}>
          <LogOut /> Log out everywhere
        </Button>
      </div>
    </details>
  );
}
