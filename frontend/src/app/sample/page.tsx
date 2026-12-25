import type { Metadata } from "next";
import Link from "next/link";
export const metadata: Metadata = { title: "Sample UniQ report | Germany vs UK CS master's", description: "Fictional profile sample: CGPA 7.2, IELTS 6.5, Rs 25 lakh total for the whole course. Germany just fits, UK does not. Conditions and unknowns named." };
export default function SamplePage() {
  return <article className="panel mx-auto max-w-3xl space-y-5 p-6 sm:p-10">
    <h1 className="font-serif text-3xl font-semibold">Sample report: one fictional profile, checked honestly</h1>
    <p><b>Profile:</b> CS master&apos;s, CGPA 7.2, IELTS 6.5, Rs 25 lakh total for the whole course, Germany vs UK. In UniQ, choose Total for whole course and enter 25 lakh, so the figure is read as a total and not per year.</p>
    <section className="well p-4"><h2 className="font-serif text-xl font-semibold">Verdict</h2>
    <p className="mt-2">Germany public can work, only just: about Rs 23 to 26.5 lakh total, no safe option, subject-credit and German A1 conditions apply at checked programmes such as Passau, Siegen and Paderborn.</p>
    <p className="mt-2">UK does not fit this budget: cheapest verified options about Rs 36.2 lakh, a gap of about Rs 11.2 lakh. Shown as over budget, not dressed as a match.</p></section>
    <h2 className="font-serif text-xl font-semibold">What every UniQ report shows</h2>
    <ul className="list-disc space-y-2 pl-5"><li>Eligibility first, budget first, ranking after. Budget can be stated per year or as a total for the whole course, and the basis is named on the results.</li><li>Total programme cost, not only per-year.</li><li>Conditions named: credits, IELTS, German level, APS, application window.</li><li>Unknowns shown as not published. No admission percentage.</li><li>Official programme page link with checked date.</li></ul>
    <div className="flex flex-wrap gap-3"><Link href="/" className="rounded-lg bg-blue px-5 py-3 font-semibold text-white">Try your profile</Link>
    <Link href="/for-counsellors" className="rounded-lg border border-line px-5 py-3 font-semibold">For counsellors and coaching</Link></div>
    <p className="text-xs text-ink-faint">Fictional sample. Planning estimates only, confirm on official pages.</p>
  </article>;
}
