import { FlaskConical } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Honest beta note. UniQ is in a feedback/beta stage and uploads are not
 * guaranteed permanent storage yet, so we say so plainly wherever a
 * student is about to hand over documents — helpful, not scary.
 */
export function BetaNote({ variant = "upload" }: { variant?: "upload" | "footer" }) {
  if (variant === "footer") {
    return (
      <p className="flex max-w-xl items-start gap-2 leading-relaxed">
        <FlaskConical className="mt-0.5 h-3.5 w-3.5 flex-none text-blue" aria-hidden />
        <span>
          <span className="font-semibold text-ink-soft">UniQ is in beta.</span> Features and
          uploads may not be stored permanently yet, so please upload copies only — never
          sensitive original documents — and keep your own originals safe.
        </span>
      </p>
    );
  }
  return (
    <div
      role="note"
      className={cn(
        "flex items-start gap-2.5 rounded-md border border-blue/25 bg-blue-wash px-4 py-3",
        "text-sm leading-relaxed text-blue-deep"
      )}
    >
      <FlaskConical className="mt-0.5 h-4 w-4 flex-none" aria-hidden />
      <p>
        <span className="font-semibold">Beta note:</span> UniQ is still in beta, so uploads may
        not be stored permanently and could be cleared between sessions. Please upload copies or
        scans only — never original or highly sensitive documents — and keep your own originals
        safe.
      </p>
    </div>
  );
}
