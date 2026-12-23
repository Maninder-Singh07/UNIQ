import { MessageSquareText } from "lucide-react";
import { FEEDBACK_URL } from "@/lib/site";

/**
 * Beta feedback entry point → the LinkedIn launch post (comments).
 *
 * Placement: a small floating pill (bottom-right, z-30 so it stays under
 * the header and under every modal) plus a footer link. The top bar is
 * already full on phones (wordmark + journey + Start over), and a
 * footer-only link would be invisible during the long wizard — the pill
 * keeps feedback one tap away without covering primary actions, which
 * sit in-flow on the left/centre. Safe-area inset keeps it clear of the
 * iPhone home indicator.
 */
export function FeedbackFloatingButton() {
  return (
    <a
      href={FEEDBACK_URL}
      target="_blank"
      rel="noopener noreferrer"
      aria-label="Give feedback on UniQ (opens the LinkedIn launch post in a new tab)"
      className="fixed right-4 z-30 inline-flex min-h-[44px] items-center gap-2 rounded-full border border-[#B9975B]/70 bg-[#0D0C0A] px-4 py-2.5 text-sm font-semibold text-[#F7F3EC] shadow-raised transition-colors hover:border-[#B9975B] hover:text-white sm:right-6"
      style={{ bottom: "calc(1rem + env(safe-area-inset-bottom, 0px))" }}
    >
      <MessageSquareText className="h-4 w-4 text-[#B9975B]" aria-hidden />
      Feedback
    </a>
  );
}

/** Footer variant — same destination, quieter styling. */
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
