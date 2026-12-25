"use client";

import { cn } from "@/lib/utils";
import { forwardRef } from "react";
import { Loader2 } from "lucide-react";

type Variant = "primary" | "outline" | "soft" | "link";

const styles: Record<Variant, string> = {
  primary: "grad-primary rounded-md text-white disabled:opacity-50 disabled:shadow-none",
  outline:
    "rounded-md border border-line-strong bg-card text-ink transition-all hover:border-blue/60 hover:text-blue-deep disabled:opacity-50",
  soft: "rounded-md bg-blue-wash text-blue-deep transition-all hover:bg-blue/25 disabled:opacity-50",
  link: "rounded-md text-blue-deep underline-offset-4 hover:underline disabled:opacity-50",
};

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  loading?: boolean;
}

/** Class string for an <a> that must look like a Button. Anchors must
 * never wrap a <button> (nested interactive elements confuse keyboard
 * and screen-reader users), so link actions use this instead. */
export function buttonClasses(variant: Variant = "outline", className?: string): string {
  return cn(
    "inline-flex min-h-[44px] items-center justify-center gap-2 px-5 py-2 text-sm font-semibold",
    styles[variant],
    className
  );
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant = "outline", loading, children, disabled, type = "button", ...props },
  ref
) {
  return (
    <button
      ref={ref}
      type={type}
      aria-busy={loading || undefined}
      disabled={disabled || loading}
      className={buttonClasses(variant, className)}
      {...props}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
});
