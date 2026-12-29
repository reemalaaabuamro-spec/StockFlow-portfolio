import { ArrowRight, Building2, Eye, EyeOff, Lock, PackageCheck, ShieldCheck, Warehouse, type LucideIcon } from "lucide-react";
import { useState, type ComponentProps, type ReactNode } from "react";
import { Stitches } from "@/components/Stitches";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

// Each one is a property of the backend that has tests. Keep it that way.
const POINTS = [
  { icon: PackageCheck, title: "Never oversell", text: "Stock is checked and taken in one step." },
  { icon: ShieldCheck, title: "Never charge twice", text: "Even when a server crashes mid-payment." },
  { icon: Building2, title: "Your data stays yours", text: "Each company sees only its own." },
];

/** The split screen of every page shown before signing in. */
export function AuthLayout({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <div className="grid min-h-screen grid-cols-1 lg:grid-cols-2">
      <section className="relative hidden flex-col justify-between bg-sidebar p-14 pr-40 text-white lg:flex">
        <div className="absolute inset-y-0 right-0 w-24 border-l-2 border-[#f0c9c4]/40 text-[#f0c9c4]"><Stitches size={6} /></div>
        <p className="flex items-center gap-3 font-display text-3xl font-bold">
          <Warehouse className="size-8" /> StockFlow
        </p>
        <div>
          <h1 className="max-w-lg text-5xl leading-tight font-bold">Orders you can trust, even on a bad day.</h1>
          <ul className="mt-10 flex flex-col gap-6">
            {POINTS.map(({ icon: Icon, title: point, text }) => (
              <li key={point} className="flex items-center gap-4">
                <span className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-white/12 ring-1 ring-white/20">
                  <Icon className="size-6" />
                </span>
                <span>
                  <span className="block text-lg font-bold">{point}</span>
                  <span className="text-white/80">{text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-sm text-white/70">Payments and shipping are simulated.</p>
      </section>

      <main className="flex flex-col items-center justify-center bg-card p-8">
        <div className="w-full max-w-md">
          <h2 className="text-4xl font-bold">{title}</h2>
          <p className="mt-2 mb-8 text-muted-foreground">{description}</p>
          {children}
        </div>
      </main>
    </div>
  );
}

type FieldProps = Omit<ComponentProps<"input">, "onChange"> & {
  id: string;
  label: string;
  icon: LucideIcon;
  onChange: (value: string) => void;
  after?: ReactNode; // a button inside the field
};

export function Field({ id, label, icon: Icon, onChange, after, ...input }: FieldProps) {
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <Icon className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-muted-foreground" />
        <Input
          {...input}
          id={id}
          required
          onChange={(e) => onChange(e.target.value)}
          className={`h-12 rounded-xl border-transparent bg-muted pl-11 text-base shadow-none md:text-base ${after ? "pr-12" : ""}`}
        />
        {after}
      </div>
    </div>
  );
}

export function PasswordField(props: Omit<FieldProps, "id" | "label" | "icon" | "type" | "after">) {
  const [visible, setVisible] = useState(false);
  return (
    <Field
      {...props}
      id="password"
      label="Password"
      icon={Lock}
      type={visible ? "text" : "password"}
      after={
        <button type="button" aria-label={visible ? "Hide password" : "Show password"} onClick={() => setVisible(!visible)}
          className="absolute top-1/2 right-2 -translate-y-1/2 rounded-lg p-2 text-muted-foreground hover:text-foreground">
          {visible ? <EyeOff className="size-5" /> : <Eye className="size-5" />}
        </button>
      }
    />
  );
}

/** The same limits as the API, so most mistakes are caught before sending. The server still checks. */
export const NEW_PASSWORD = { autoComplete: "new-password", minLength: 8, maxLength: 72, placeholder: "At least 8 characters" };

export function SubmitButton({ busy, label, busyLabel }: { busy: boolean; label: string; busyLabel: string }) {
  return (
    <Button disabled={busy} className="mt-2 h-13 text-base font-bold">
      {busy ? busyLabel : label}
      <ArrowRight />
    </Button>
  );
}
