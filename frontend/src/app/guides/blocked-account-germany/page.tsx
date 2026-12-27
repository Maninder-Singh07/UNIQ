import {
  GuideLinks, GuideShell, GuideTable, guideMetadata,
} from "@/components/guides/GuideShell";

export const metadata = guideMetadata(
  "blocked-account-germany",
  "Blocked account Germany 2027: amount and steps",
  "11,904 euro for 12 months, 992 euro released monthly. What a blocked account is, when to open it, and mistakes that delay visas."
);

export default function GuidePage() {
  return (
    <GuideShell
      slug="blocked-account-germany"
      headline="Blocked account Germany 2027: amount, how it works, mistakes"
      breadcrumbName="Blocked account Germany"
      faqs={[
        { q: "How much is the blocked account for Germany in 2027?",
          a: "For degree study, plan on 11,904 euro for 12 months, 992 euro per month, and confirm the current figure on your German mission page before transferring, because the amount is announced each year." },
        { q: "Is the blocked account refundable?",
          a: "It is your money. After arrival it is released monthly. If you do not travel, providers refund through a process that usually needs mission or immigration office confirmation. Read the terms before paying." },
        { q: "Can a scholarship replace the blocked account?",
          a: "Sometimes partly or fully, depending on the scholarship and mission rules. A partial scholarship may still need a top-up. Your mission decides." },
      ]}
      sources={[
        { label: "DAAD programme page stating 11,904 euro per year, 992 euro per month, since 1 Jan 2025",
          url: "https://www2.daad.de/deutschland/studienangebote/international-programmes/en/detail/3632/" },
        { label: "APS India leaflet for APS timing and fee context",
          url: "https://aps-india.de/wp-content/uploads/2026/11/Leaflet_BA-Graduates_English-1.pdf" },
      ]}
    >
      <h1 className="font-serif text-3xl font-semibold leading-tight">
        Blocked account Germany 2027: amount, how it works, mistakes
      </h1>
      <p>
        Short answer: for degree study, the blocked account amount is
        11,904 euro for 12 months, released at 992 euro per month after you
        arrive in Germany. It is your own living money, not a fee. The
        amount has applied since 1 January 2025. Confirm the current figure
        on your German mission or the Consular Services Portal before you
        transfer, because it is announced each year. At an illustrative
        105 rupees per euro, 11,904 euro is about 12.5 lakh rupees.
        Recalculate at the rate on the day you pay.
      </p>
      <h2 className="font-serif text-xl font-semibold">How it works</h2>
      <ol className="list-decimal space-y-2 pl-5">
        <li>You open a blocked account (Sperrkonto) with a provider and transfer the required amount, plus provider and transfer fees.</li>
        <li>The provider issues a confirmation. You use it as proof of funds in the student visa application.</li>
        <li>After arrival and activation, money is released monthly, up to 992 euro per month for degree study, into your regular German account.</li>
        <li>If plans change and you do not travel, providers have a refund process that usually needs the mission or immigration office to confirm the visa situation. Read the provider terms before paying.</li>
      </ol>
      <p>
        The German Federal Foreign Office does not recommend a specific
        provider. Compare provider fees and terms yourself, and be careful
        with any agent who pushes one provider without explaining
        alternatives and charges.
      </p>
      <h2 className="font-serif text-xl font-semibold">Amounts by purpose</h2>
      <GuideTable
        head={["Purpose", "Per month", "Total"]}
        rows={[
          ["Degree study, Studienkolleg, preparatory language course", "992 euro", "11,904 euro for 12 months"],
          ["Looking for a study place, or language course not preparing for study", "1,091 euro", "Depends on how many months your visa must cover. Confirm the months and total on your mission page"],
        ]}
      />
      <p>
        Do not mix the two figures. Most masters applicants with an admission
        use the 992 euro row. Scholarship holders may need a smaller top-up
        or a different proof. Your mission decides what it accepts.
      </p>
      <h2 className="font-serif text-xl font-semibold">Timing</h2>
      <p>
        Open the account after admission, early enough that transfer and
        confirmation do not delay the visa appointment. Do not transfer
        before you understand the refund terms, and do not leave it to the
        last week. Keep APS timing in the same calendar, because APS from
        India takes at least two weeks and often longer.
      </p>
      <h2 className="font-serif text-xl font-semibold">Common mistakes</h2>
      <ul className="list-disc space-y-2 pl-5">
        <li>Counting the blocked account as a fee on top of living cost. It is the first year living money.</li>
        <li>Using an old amount from a blog or video. Older figures like 934 euro per month are out of date.</li>
        <li>Forgetting provider fees, transfer charges and exchange rate movement. Transfer a small buffer if the provider allows it.</li>
        <li>Assuming part time work replaces the proof. It does not. The proof comes before the visa.</li>
        <li>Paying an agent to arrange the account without seeing provider terms, fees and refund rules in writing.</li>
        <li>Uploading real financial documents to beta tools. UniQ beta is anonymised testing only.</li>
      </ul>
      <h2 className="font-serif text-xl font-semibold">What to confirm officially</h2>
      <p>
        Current amount for your visa type, accepted proof alternatives, and
        document list: your German mission in India and the Consular
        Services Portal. Provider fees and refund terms: the provider page,
        in writing, before transfer. Treat any report that the 2027 amount
        stays at 992 euro per month as unconfirmed until your mission page
        shows it.
      </p>
      <GuideLinks />
    </GuideShell>
  );
}
