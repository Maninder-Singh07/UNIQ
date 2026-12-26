"use client";

import { GraduationCap, RotateCcw } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { isProfileComplete, useProfile } from "@/hooks/useProfile";

/**
 * Persistent product chrome — the app finally has a home. A quiet white
 * bar with the wordmark, a live journey indicator (Profile → Matches →
 * Compare) that doubles as navigation, and Start over.
 */
export function TopBar() {
  const pathname = usePathname();
  const router = useRouter();
  const { profile, reset, compareKeys } = useProfile();
  const hasProfile = isProfileComplete(profile);

  const steps = [
    { href: "/", label: "Profile", enabled: true, active: pathname === "/" },
    {
      href: "/results",
      label: "Matches",
      enabled: hasProfile,
      active: pathname.startsWith("/results") || pathname.startsWith("/university"),
    },
    {
      href: "/compare",
      label: `Compare${compareKeys.length ? ` · ${compareKeys.length}` : ""}`,
      enabled: compareKeys.length >= 2,
      active: pathname.startsWith("/compare"),
    },
  ];

  const stepLinks = steps.map((s, i) => (
    <span key={s.label} className="flex items-center">
      {i > 0 && <span className="mx-0.5 h-px w-3 bg-line-strong sm:mx-1 sm:w-5" aria-hidden />}
      {s.enabled ? (
        <Link
          href={s.href}
          aria-current={s.active ? "step" : undefined}
          className={`inline-flex min-h-[44px] items-center whitespace-nowrap rounded-full px-2.5 py-1.5 text-[13px] font-semibold transition-colors sm:px-3.5 sm:text-sm ${
            s.active ? "bg-blue-wash text-blue-deep" : "text-ink-soft hover:text-ink"
          }`}
        >
          {i + 1}. {s.label}
        </Link>
      ) : (
        <span
          title={
            s.label.startsWith("Compare")
              ? "Pick at least two universities to compare"
              : "Complete your profile first"
          }
          aria-disabled="true"
          className="inline-flex min-h-[44px] cursor-not-allowed items-center whitespace-nowrap rounded-full px-2.5 py-1.5 text-[13px] font-semibold text-ink-faint sm:px-3.5 sm:text-sm"
        >
          {i + 1}. {s.label}
        </span>
      )}
    </span>
  ));

  return (
    <header className="sticky top-0 z-40 border-b border-line bg-paper/90 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-shell items-center justify-between gap-4 px-4 sm:px-6">
        <Link href="/" className="flex min-h-[44px] items-center gap-2.5" aria-label="UniQ home">
          <span className="grad-primary flex h-9 w-9 items-center justify-center rounded-md text-white">
            <GraduationCap className="h-5 w-5" aria-hidden />
          </span>
          <span className="font-serif text-xl font-semibold tracking-tight">
            Uni<span className="text-blue">Q</span>
          </span>
        </Link>

        <nav aria-label="Your journey" className="hidden items-center gap-1 sm:flex">
          {stepLinks}
        </nav>

        <nav aria-label="UniQ tools" className="hidden items-center gap-1 lg:flex">
          <Link
            href="/universities"
            aria-current={pathname.startsWith("/universities") ? "page" : undefined}
            className={`inline-flex min-h-[44px] items-center whitespace-nowrap rounded-full px-3 py-1.5 text-sm font-semibold transition-colors ${
              pathname.startsWith("/universities")
                ? "bg-blue-wash text-blue-deep"
                : "text-ink-soft hover:text-ink"
            }`}
          >
            Find a university
          </Link>
          <Link
            href="/ask"
            aria-current={pathname.startsWith("/ask") ? "page" : undefined}
            className={`inline-flex min-h-[44px] items-center whitespace-nowrap rounded-full px-3 py-1.5 text-sm font-semibold transition-colors ${
              pathname.startsWith("/ask")
                ? "bg-blue-wash text-blue-deep"
                : "text-ink-soft hover:text-ink"
            }`}
          >
            Ask UniQ
          </Link>
        </nav>

        <button
          onClick={() => {
            if (
              !window.confirm(
                "Start over? This clears your profile, comparison, saved profiles, saved name and SOP answers from this browser."
              )
            )
              return;
            reset();
            router.push("/");
          }}
          className="flex min-h-[44px] items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-semibold text-ink-soft transition-colors hover:text-red"
          title="Clears your profile, comparison, saved profiles, saved name and SOP answers from this browser."
        >
          <RotateCcw className="h-4 w-4" aria-hidden /> Start over
        </button>
      </div>
      {/* Mobile journey row — the unlock state/navigation must not vanish
          on phones (previously nav was hidden below sm entirely). */}
      <nav
        aria-label="Your journey"
        className="mx-auto flex max-w-shell items-center justify-center gap-0.5 overflow-x-auto border-t border-line px-2 py-1.5 sm:hidden"
      >
        {stepLinks}
      </nav>
    </header>
  );
}
