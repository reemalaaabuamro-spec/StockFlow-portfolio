import type { LucideIcon } from "lucide-react";

export function EmptyState({ icon: Icon, title, text }: { icon: LucideIcon; title: string; text: string }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
      <span className="mb-2 rounded-full bg-secondary p-4">
        <Icon className="size-8 text-primary" />
      </span>
      <p className="text-lg font-semibold">{title}</p>
      <p className="max-w-sm text-muted-foreground">{text}</p>
    </div>
  );
}
