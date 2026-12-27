import {
  GuideLinks, GuideShell, GuideTable, guideMetadata,
} from "@/components/guides/GuideShell";

export const metadata = guideMetadata(
  "germany-vs-uk-cs-masters-cost",
  "Germany vs UK masters cost: 25 lakh budget",
  "1 year UK vs 2 year Germany, whole course cost in rupees. Which one can fit a 25 lakh total budget, and when neither does."
);

export default function GuidePage() {
  return (
    <GuideShell
      slug="germany-vs-uk-cs-masters-cost"
      headline="Germany vs UK masters cost: which fits a 25 lakh budget"
      breadcrumbName="Germany vs UK masters cost"
      faqs={[
        { q: "Which is cheaper, Germany or UK masters?",
          a: "For whole course cost, Germany is usually cheaper because tuition is often zero, even over 2 years. The UK is shorter but tuition plus living usually costs more in total." },
        { q: "Can I do a UK masters in 25 lakh total?",
          a: "Rarely. 25 lakh rupees is about 20,800 pounds at the illustrative rate, and tuition alone is often near or above that. A large confirmed scholarship is the usual exception." },
        { q: "Is Germany worth 2 years instead of 1?",
          a: "It depends on budget, programme fit and how soon you need to earn. Compare whole course cost and eligibility first, then decide on time." },
      ]}
      sources={[
        { label: "DAAD (Germany tuition pattern, semester contribution, living estimate, blocked account 992 euro per month)",
          url: "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/detail/3632/" },
        { label: "APS India leaflet (18,000 rupees, non-refundable)",
          url: "https://aps-india.de/wp-content/uploads/2026/11/Leaflet_BA-Graduates_English-1.pdf" },
        { label: "GOV.UK financial evidence guidance (confirm the maintenance figure for your application date; it rose to 1,203 / 1,570 pounds from 30 Nov 2026 under HC 584)",
          url: "https://www.gov.uk/guidance/financial-evidence-for-student-and-child-student-route-applicants" },
      ]}
    >
      <h1 className="font-serif text-3xl font-semibold leading-tight">
        Germany vs UK masters cost: which fits a 25 lakh budget
      </h1>
      <p>
        Short answer: with 25 lakh rupees total for the whole course, Germany
        can fit for some students and the UK usually cannot. Germany is
        2 years with tuition often zero, so living cost decides. The UK is
        1 year, but tuition plus living cost usually breaks 25 lakh before
        flights. Rupee figures use illustrative rates of 105 rupees per euro
        and 120 rupees per pound. Recalculate at the rate on the day you pay.
      </p>
      <h2 className="font-serif text-xl font-semibold">Whole course cost, side by side</h2>
      <GuideTable
        head={["Item", "Germany, 2 years", "UK, 1 year"]}
        rows={[
          ["Tuition", "0 euro at many public universities; exceptions in Baden-Württemberg (1,500 euro per semester) and some Bavarian universities", "Estimate: commonly 18,000 to 35,000 pounds for a masters. This range is an estimate, not an official figure. Check the exact programme page"],
          ["Living cost", "DAAD estimate 900 to 1,200 euro per month; 21,600 to 28,800 euro over 24 months", "Visa maintenance proof: 1,203 pounds per month outside London, 1,570 in London, up to 9 months, for applications on or after 30 Nov 2026 (Home Office Statement of Changes HC 584). Before that date it was 1,171 / 1,529. Real spending can be higher"],
          ["Proof of funds", "Blocked account 11,904 euro for first year (992 per month), your own money released monthly", "Tuition balance plus maintenance held 28 days; confirm current figure on GOV.UK"],
          ["Extra paperwork cost", "APS 18,000 rupees non-refundable, IELTS, uni-assist where required, visa, flight", "IELTS or accepted alternative, visa and health surcharge, flight. Check GOV.UK for current fees"],
          ["Rough total", "About 24 to 32 lakh rupees, city and state decide", "Often 34 lakh rupees and above at the illustrative rate, programme decides"],
          ["Fits 25 lakh total?", "Sometimes: low cost city, no-tuition state, tight spending", "Rarely, unless tuition is unusually low or a real scholarship covers a large part"],
        ]}
      />
      <p>
        25 lakh rupees is about 20,800 pounds total at the illustrative rate.
        If UK tuition alone is near or above that, the budget is already
        broken, whatever the living cost table says. That one check ends most
        wrong shortlists.
      </p>
      <h2 className="font-serif text-xl font-semibold">Time and work, in plain words</h2>
      <p>
        Germany takes longer, usually 2 years, and you may need APS and
        blocked account steps before the visa. The UK finishes in 1 year,
        which means earning sooner if you find work, but also paying
        everything sooner. Post study work rules change in both countries.
        Check the official immigration pages for the rules that apply to
        your intake, and never trust a promise of a job or visa from any
        agent or tool, including UniQ.
      </p>
      <h2 className="font-serif text-xl font-semibold">Who should pick which</h2>
      <p>
        Pick Germany if total budget is the hard limit, you can give it
        2 years, and your target programmes are in no-tuition states or you
        have priced the exception honestly.
      </p>
      <p>
        Pick the UK if the 1 year finish matters most, the exact programme
        fits your subject, and the whole course total genuinely fits your
        money without hoping part time work covers tuition.
      </p>
      <p>
        Pick neither yet if the table only works with a scholarship you do
        not have, a loan you have not checked, or earnings you have not
        started. Fix the budget or the country list first.
      </p>
      <h2 className="font-serif text-xl font-semibold">Sample profile</h2>
      <p>
        Fictional profile: CGPA 7.2, IELTS 6.5, 25 lakh total. In UniQ&apos;s
        sample report, Germany just fits for this profile and the UK does
        not. Your profile will differ. Eligibility (subject match, CGPA,
        IELTS bands, APS timing) can remove programmes that look affordable.
      </p>
      <GuideLinks />
    </GuideShell>
  );
}
