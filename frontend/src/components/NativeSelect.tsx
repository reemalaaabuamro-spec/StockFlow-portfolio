import type { ComponentProps } from "react";

/** The browser's own select in our style: keyboard and screen reader support come with it. */
export function NativeSelect(props: ComponentProps<"select">) {
  return (
    <select
      {...props}
      className="h-10 min-w-56 rounded-md border border-input bg-card px-3 text-sm font-medium shadow-xs outline-none hover:border-primary focus-visible:ring-[3px] focus-visible:ring-ring/50"
    />
  );
}
