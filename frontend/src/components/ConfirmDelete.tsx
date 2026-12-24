import { Trash2 } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

/** Two steps instead of the browser's confirm box: nothing is sent by the first click. */
export function ConfirmDelete({ what, verb = "Delete", disabled, onConfirm }: { what: string; verb?: string; disabled?: boolean; onConfirm: () => void }) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <Button size="sm" variant="ghost" aria-label={`${verb} ${what}`} disabled={disabled} onClick={() => setAsking(true)}>
        <Trash2 /> {verb}
      </Button>
    );
  }
  return (
    <span className="inline-flex gap-1">
      <Button size="sm" variant="destructive" aria-label={`Confirm ${verb.toLowerCase()} ${what}`} disabled={disabled}
        onClick={() => { setAsking(false); onConfirm(); }}>
        Yes, {verb.toLowerCase()}
      </Button>
      <Button size="sm" variant="outline" onClick={() => setAsking(false)}>Cancel</Button>
    </span>
  );
}
