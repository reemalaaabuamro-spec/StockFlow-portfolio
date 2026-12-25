import type { ReactNode } from "react";

/** Shown only on the public demo (docs/deploy.md), where some things work differently. */
export function DemoNote({ children }: { children: ReactNode }) {
  if (import.meta.env.VITE_LIVE_DEMO !== "true") return null;
  return <p role="note" className="mb-5 rounded-xl bg-[#fdf0d0] px-4 py-3 text-[#7c5008]">{children}</p>;
}
