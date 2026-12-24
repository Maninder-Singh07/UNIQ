import { cn } from "@/lib/utils";

/** Form field with a floating-feel label block and inline feedback. */
export function Field({
  label,
  icon,
  hint,
  error,
  children,
  className,
  htmlFor,
}: {
  label: string;
  htmlFor?: string;
  icon?: React.ReactNode;
  hint?: string;
  error?: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("group block", className)}>
      <label htmlFor={htmlFor} className="mb-1.5 flex items-center gap-1.5 text-[13px] font-semibold text-ink-soft transition-colors group-focus-within:text-blue-deep">
        {icon && <span className="text-ink-faint transition-colors group-focus-within:text-blue-deep">{icon}</span>}
        {label}
      </label>
      {children}
      {hint && !error && <span className="mt-1.5 block animate-rise text-xs font-medium text-green">{hint}</span>}
      {error && <span className="mt-1.5 block animate-rise text-xs font-medium text-red" role="alert">{error}</span>}
    </div>
  );
}

// text-base (16px) on purpose: smaller input text makes iOS Safari
// zoom the page on focus. min-h keeps every input a 44px tap target.
export const inputClass =
  "min-h-[44px] w-full rounded-md border border-line-strong bg-card px-3.5 py-2.5 text-base text-ink placeholder:text-ink-faint focus:border-blue focus:bg-card focus:outline-none focus:ring-2 focus:ring-blue/25 hover:border-blue/40 transition-all duration-200 appearance-none " +
  // custom chevron for selects (indigo, matches the accent)
  "[&:is(select)]:bg-[url('data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 width=%2216%22 height=%2216%22 fill=%22none%22><path d=%22M4 6l4 4 4-4%22 stroke=%22%2344403C%22 stroke-width=%222%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/></svg>')] [&:is(select)]:bg-[right_0.9rem_center] [&:is(select)]:bg-no-repeat [&:is(select)]:pr-10";
