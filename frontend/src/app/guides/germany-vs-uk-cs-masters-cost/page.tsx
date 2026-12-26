import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/site";

const GUIDE_TITLE = "Germany vs UK CS master's cost for Indian students";
const GUIDE_DESC =
  "Budget-first comparison: Germany public CS master's often fits near Rs 25 lakh total for the whole course, UK usually needs more. Eligibility, IELTS, APS and blocked account explained with official-page checks.";
export const metadata: Metadata = {
  title: GUIDE_TITLE,
  description: GUIDE_DESC,
  alternates: { canonical: `${SITE_URL}/guides/germany-vs-uk-cs-masters-cost` },
  openGraph: { title: GUIDE_TITLE, description: GUIDE_DESC, url: `${SITE_URL}/guides/germany-vs-uk-cs-masters-cost` },
  twitter: { title: GUIDE_TITLE, description: GUIDE_DESC },
};

export default function GuidePage() {
  return (
    <article className="panel mx-auto max-w-3xl space-y-5 p-6 sm:p-10">
      <h1 className="font-serif text-3xl font-semibold">Germany vs UK: CS master&apos;s cost, without the sales pitch</h1>
      <p>For a fictional profile checked by UniQ in December 2026 (CGPA 7.2, IELTS 6.5, Rs 25 lakh total for the whole course, entered in UniQ with the Total for whole course budget option), Germany public programmes could just fit at about Rs 23 to 26.5 lakh for the full programme. The cheapest verified UK options were about Rs 36.2 lakh, a gap of about Rs 11.2 lakh. Your profile will differ.</p>
      <h2 className="font-serif text-xl font-semibold">What changes the answer</h2>
      <ul className="list-disc space-y-2 pl-5">
        <li><b>Germany:</b> tuition is often zero at public universities, but semester fees, living cost, APS and the blocked account (EUR 11,904 per year figure checked Dec 2026) still decide the budget. Subject-credit rules can block an otherwise strong profile.</li>
        <li><b>UK:</b> one-year programmes save time, but tuition is the main cost. Conversion courses help non-CS backgrounds; check the exact IELTS floor and deposit on the official page.</li>
        <li><b>Both:</b> no tool can promise admission. UniQ shows conditions and unknowns, never an admission percentage.</li>
      </ul>
      <h2 className="font-serif text-xl font-semibold">Check your own profile</h2>
      <p>UniQ checks eligibility and budget first, then ranks. Enter budget per year or as a total for the whole course, matching the figure you have. Verified programmes show source, checked date, total programme cost and application window.</p>
      <Link href="/" className="inline-block rounded-lg bg-blue px-5 py-3 font-semibold text-white">Try UniQ free beta</Link>
      <p className="text-xs text-ink-faint">Planning estimates only. Confirm fees, deadlines and requirements on the official programme page before applying.</p>
    </article>
  );
}
