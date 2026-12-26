import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Page not found",
  robots: { index: false, follow: false },
};

export default function NotFound() {
  return (
    <div className="panel mx-auto max-w-md p-10 text-center">
      <p className="font-serif text-2xl font-semibold">This page is not here</p>
      <p className="mt-2 text-sm leading-relaxed text-ink-soft">
        The link may be old. Your profile answers, if any, are still kept in this browser.
      </p>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <Link href="/" className="rounded-lg bg-blue px-5 py-3 font-semibold text-white">
          Start the shortlist
        </Link>
        <Link href="/sample" className="rounded-lg border border-line px-5 py-3 font-semibold">
          See a sample report
        </Link>
      </div>
    </div>
  );
}
