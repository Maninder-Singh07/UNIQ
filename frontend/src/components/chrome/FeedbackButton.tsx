"use client";

import { MessageSquareText } from "lucide-react";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { FEEDBACK_URL } from "@/lib/site";
import { useProfile } from "@/hooks/useProfile";

/**
 * Beta feedback entry point to the LinkedIn launch post (comments).
 *
 * Placement: a small floating pill (bottom-right, z-30 so it stays under
 * the header and under every modal) plus a footer link. Two places have
 * their own bottom bar, and the pill must not cover either:
 * - results with the compare tray open: the pill hides (footer link
 *   remains), because the tray height changes with chip count.
 * - home on mobile: the wizard Continue bar is sticky, so the pill
 *   sits above it.
 * Safe-area inset keeps it clear of the iPhone home indicator.
 */
export function FeedbackFloatingButton() {
  const pathname = usePathname();
  const { compareKeys } = useProfile();
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 240);
    on(); window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  if (pathname === "/results" && compareKeys.length > 0) return null;
  const aboveStickyBar = pathname === "/";
  return (
    <a
      href={FEEDBACK_URL}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="Give feedback on UniQ (opens the LinkedIn launch post in a new tab)"
      className={`${pathname === "/" || pathname === "/results" ? "hidden sm:inline-flex" : "inline-flex"} fixed right-4 z-30 min-h-[44px] items-center gap-2 rounded-full border border-[#B9975B]/70 bg-[#0D0C0A] px-3 py-2 text-xs sm:px-4 sm:py-2.5 sm:text-sm font-semibold text-[#F7F3EC] shadow-raised transition-colors hover:border-[#B9975B] hover:text-white sm:right-6 ${
        aboveStickyBar
          ? "bottom-[calc(5.75rem+env(safe-area-inset-bottom,0px))] sm:bottom-[calc(1rem+env(safe-area-inset-bottom,0px))]"
          : "bottom-[calc(1rem+env(safe-area-inset-bottom,0px))]"
      }`}
    >
      <MessageSquareText className="h-4 w-4 flex-none text-[#B9975B]" aria-hidden />
      <span className={scrolled || pathname === "/results" ? "sr-only sm:not-sr-only" : ""}>Feedback</span>
    </a>
  );
}

/** Footer variant, same destination, quieter styling. */
export function FeedbackFooterLink() {
  return (
    <a
      href={FEEDBACK_URL}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex min-h-[44px] items-center gap-1.5 rounded-full border border-line-strong px-3.5 py-1.5 text-xs font-semibold text-blue-deep transition-colors hover:border-blue/60 hover:text-ink"
    >
      <MessageSquareText className="h-3.5 w-3.5" aria-hidden />
      Give feedback on LinkedIn
    </a>
  );
}
