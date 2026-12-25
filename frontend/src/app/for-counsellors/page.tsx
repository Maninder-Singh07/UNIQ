import type { Metadata } from "next";
import Link from "next/link";
export const metadata: Metadata = { title: "UniQ for counsellors and IELTS coaching", description: "Free beta trial: sample report, one anonymous profile, eligibility and total cost checked on official pages. No documents, no admission promise." };
export default function ForCounsellors() {
  return <article className="panel mx-auto max-w-3xl space-y-5 p-6 sm:p-10">
    <h1 className="font-serif text-3xl font-semibold">For counsellors and IELTS coaching</h1>
    <p>UniQ is a free beta shortlist checker for CS and IT master&apos;s profiles, Germany public vs UK first. It checks eligibility and budget before ranking. Budget can be entered per year or as a total for the whole course, and the results name the basis used. with official-page source and checked date on verified programmes.</p>
    <h2 className="font-serif text-xl font-semibold">Trial, in three steps</h2>
    <ol className="list-decimal space-y-2 pl-5"><li>Open the sample report and send corrections from any verified card.</li><li>Run one anonymous profile: course, CGPA band, IELTS, budget (per year or total for the whole course, whichever figure the family gave), intake. No name, no documents.</li><li>Print, share or download the shortlist for the student conversation.</li></ol>
    <p>No admission or visa promise. Official programme page is final authority. SOP outline, checklist, compare, report and corrections are open for anonymised testing. Only real documents, personal data and application submission stay locked.</p>
    <div className="flex flex-wrap gap-3"><Link href="/sample" className="rounded-lg bg-blue px-5 py-3 font-semibold text-white">Open sample report</Link>
    <Link href="/" className="rounded-lg border border-line px-5 py-3 font-semibold">Try UniQ</Link></div>
  </article>;
}
