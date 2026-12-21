import { Mail } from "lucide-react";
import { useState } from "react";
import { request } from "@/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

/** Asks for a new confirmation email. The server answers the same for every address, so the answer is
 *  shown as it is and says nothing about whether the address exists. Given no address, it asks for one. */
export function ResendEmail({ email: given }: { email?: string }) {
  const [typed, setTyped] = useState("");
  const [pending, setPending] = useState(false);
  const [answer, setAnswer] = useState<{ text: string; failed: boolean } | null>(null);
  const email = given ?? typed;

  async function resend() {
    setPending(true);
    setAnswer(null);
    try {
      const done = await request<{ detail: string }>("/auth/resend-confirmation", { method: "POST", body: { email } });
      setAnswer({ text: done.detail, failed: false });
    } catch (failure) {
      setAnswer({ text: (failure as Error).message, failed: true });
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {given === undefined && (
        <div className="relative">
          <Mail className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted-foreground" />
          <Input type="email" aria-label="Your email address" placeholder="you@company.com" value={typed}
            onChange={(e) => setTyped(e.target.value)} className="h-12 rounded-xl border-transparent bg-muted pl-11 text-base shadow-none md:text-base" />
        </div>
      )}
      <Button type="button" variant="outline" className="h-11 rounded-full" disabled={pending || email === ""} onClick={() => void resend()}>
        {pending ? "Sending…" : "Resend email"}
      </Button>
      {answer && (
        <p role="status" className={answer.failed ? "text-destructive" : "text-muted-foreground"}>
          {answer.text}
        </p>
      )}
    </div>
  );
}
