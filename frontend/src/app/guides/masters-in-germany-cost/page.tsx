import {
  GuideLinks, GuideShell, GuideTable, guideMetadata,
} from "@/components/guides/GuideShell";

export const metadata = guideMetadata(
  "masters-in-germany-cost",
  "Masters in Germany cost for Indian students",
  "Total 2 year budget in rupees: tuition, semester fee, blocked account, APS, IELTS and living cost. Verified figures and estimates labelled."
);

export default function GuidePage() {
  return (
    <GuideShell
      slug="masters-in-germany-cost"
      headline="Masters in Germany cost for Indian students: total budget in rupees"
      breadcrumbName="Masters in Germany cost"
      faqs={[
        { q: "Is Germany really free for Indian masters students?",
          a: "Tuition at many public universities is zero. Living cost, semester contribution, APS, IELTS, visa and flight are not free. Some states and universities charge tuition, so check your exact programme." },
        { q: "Can I do a masters in Germany in 25 lakh total?",
          a: "Sometimes, in a low cost city at a no-tuition university with tight spending. In an expensive city or a tuition-charging state, the same degree can cost 30 lakh or more. Make the whole course table before deciding." },
        { q: "Is the blocked account a fee?",
          a: "No. It is your own living money, proved in advance and released monthly after arrival. Provider and transfer fees are separate and small compared with the deposit." },
      ]}
      sources={[
        { label: "DAAD cost and tuition pages (tuition generally none at state universities, semester contribution 70 to 430 euro, living 900 to 1,200 euro per month, blocked account 992 euro per month since 1 Jan 2025)",
          url: "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/detail/3632/" },
        { label: "APS India leaflet, fee 18,000 rupees non-refundable",
          url: "https://aps-india.de/wp-content/uploads/2026/11/Leaflet_BA-Graduates_English-1.pdf" },
        { label: "TUM tuition fees for non-EU students (masters usually 4,000 or 6,000 euro per semester, 4,600 or 6,800 from winter 2027/28)",
          url: "https://www.tum.de/en/studies/fees/tuition" },
      ]}
    >
      <h1 className="font-serif text-3xl font-semibold leading-tight">
        Masters in Germany cost for Indian students: total budget in rupees
      </h1>
      <p>
        Short answer: for a 2 year public university masters with no tuition,
        plan roughly 24 to 32 lakh rupees total, depending mainly on city
        living cost. A 25 lakh total can work only in a low cost city, at a
        no-tuition university, with tight spending. It is not the average
        case. Rupee figures below use an illustrative rate of 105 rupees per
        euro. Recalculate at the rate on the day you pay.
      </p>
      <h2 className="font-serif text-xl font-semibold">The total cost table</h2>
      <GuideTable
        head={["Item", "Amount", "Label"]}
        rows={[
          ["Tuition, most public universities", "0 euro", "Verified pattern, check programme page"],
          ["Tuition exception: Baden-Württemberg", "1,500 euro per semester for non-EU students", "Verified pattern, check university page"],
          ["Tuition exception: some Bavarian universities, e.g. TUM masters", "usually 4,000 or 6,000 euro per semester, rising to 4,600 or 6,800 for new enrolments from winter 2027/28", "TUM published bands, check programme page"],
          ["Semester contribution", "about 70 to 430 euro per semester", "DAAD range, exact fee on university page"],
          ["Living cost, 24 months", "900 to 1,200 euro per month, so 21,600 to 28,800 euro", "DAAD estimate range"],
          ["Blocked account proof, first year", "11,904 euro (992 euro per month)", "Verified amount since 1 Jan 2025, confirm before transfer"],
          ["APS certificate (India)", "18,000 rupees, non-refundable", "APS India leaflet, Oct 2026"],
          ["IELTS, uni-assist, visa, flight, insurance setup", "budget 1 to 1.5 lakh rupees together", "Estimate, fees change"],
        ]}
      />
      <p>
        Important: the blocked account is not extra on top of living cost. It
        is your first year living money, shown in advance and released
        monthly. Counting both blocked account and 12 months living cost
        double counts the same money. Many agent tables make exactly this
        mistake, in both directions.
      </p>
      <h2 className="font-serif text-xl font-semibold">What the total looks like</h2>
      <p>
        No-tuition university, low cost city: living about 21,600 euro over
        2 years, semester contribution about 600 to 1,700 euro total, plus
        APS, IELTS, visa and flight. Total roughly 24 to 26 lakh rupees at
        the illustrative rate.
      </p>
      <p>
        No-tuition university, expensive city: living toward 28,800 euro
        pushes the total toward 30 to 32 lakh rupees.
      </p>
      <p>
        Baden-Württemberg adds 6,000 euro tuition over 4 semesters, about
        6.3 lakh rupees. A charging Bavarian masters can add far more. State
        choice is a budget choice.
      </p>
      <h2 className="font-serif text-xl font-semibold">What part time work can and cannot do</h2>
      <p>
        Part time work can help with monthly spending after you settle. It
        cannot replace the blocked account proof for the visa, and it should
        not be the plan for rent in month one. Treat any earnings as a
        buffer, not as budget.
      </p>
      <h2 className="font-serif text-xl font-semibold">Checklist before you shortlist</h2>
      <ol className="list-decimal space-y-2 pl-5">
        <li>Fix total budget for the whole course, not per year.</li>
        <li>Check tuition on the exact programme page, including state exceptions.</li>
        <li>Check semester contribution and what it includes (transport ticket or not).</li>
        <li>Start APS early. It takes at least two weeks and often longer, and the fee is not refunded.</li>
        <li>Confirm the blocked account amount on your German mission page before transferring.</li>
        <li>Keep IELTS band minimums from the programme page, not from a counsellor screenshot.</li>
      </ol>
      <p>
        UniQ checks eligibility and total budget first and labels verified
        facts vs estimates. Try it with an anonymised profile, no real
        documents in beta. No admission or visa promise.
      </p>
      <GuideLinks />
    </GuideShell>
  );
}
