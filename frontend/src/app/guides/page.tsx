import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/site";

const TITLE = "Study abroad cost guides";
const DESC =
  "Plain cost guides with official sources and checked dates: masters in Germany cost, Germany vs UK on a 25 lakh budget, and the Germany blocked account. Estimates labelled, no admission promise.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESC,
  alternates: { canonical: `${SITE_URL}/guides` },
  openGraph: { title: TITLE, description: DESC, url: `${SITE_URL}/guides` },
  twitter: { title: TITLE, description: DESC },
};

const GUIDES = [
  {
    href: "/guides/masters-in-germany-cost",
    title: "Masters in Germany cost for Indian students",
    text: "Total 2 year budget in rupees: tuition, semester fee, blocked account, APS, IELTS and living cost, with verified figures and estimates labelled.",
  },
  {
    href: "/guides/germany-vs-uk-cs-masters-cost",
    title: "Germany vs UK masters cost: which fits a 25 lakh budget",
    text: "1 year UK vs 2 year Germany, whole course cost side by side, and when neither fits the budget honestly.",
  },
  {
    href: "/guides/blocked-account-germany",
    title: "Blocked account Germany: amount, how it works, mistakes",
    text: "11,904 euro for 12 months, 992 euro released monthly. What it is, when to open it, and mistakes that delay visas.",
  },
];

export default function GuidesPage() {
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Home", item: SITE_URL },
      { "@type": "ListItem", position: 2, name: "Guides", item: `${SITE_URL}/guides` },
    ],
  };
  return (
    <div className="mx-auto min-w-0 max-w-3xl">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }}
      />
      <p className="text-xs font-bold uppercase tracking-[0.18em] text-blue-deep">
        UniQ guides · Sources shown
      </p>
      <h1 className="mt-2 font-serif text-[32px] font-semibold leading-[1.15] tracking-tight sm:text-[40px]">
        Study abroad costs, without the sales pitch.
      </h1>
      <p className="mt-3 max-w-2xl text-[15px] leading-[1.8] text-ink-soft">
        Each guide shows its official sources and the date figures were
        checked, labels estimates as estimates, and says what is unknown.
        UniQ is free for students worldwide and never promises admission
        or a visa.
      </p>
      <div className="mt-6 space-y-4">
        {GUIDES.map((g) => (
          <article key={g.href} className="panel min-w-0 p-5 sm:p-6">
            <h2 className="font-serif text-xl font-semibold leading-snug">
              <Link href={g.href} className="underline-offset-4 hover:text-blue-deep hover:underline">
                {g.title}
              </Link>
            </h2>
            <p className="mt-1.5 text-sm leading-relaxed text-ink-soft">{g.text}</p>
            <Link
              href={g.href}
              className="mt-2 inline-flex min-h-[44px] items-center text-sm font-semibold text-blue-deep underline underline-offset-4"
            >
              Read the guide
            </Link>
          </article>
        ))}
      </div>
      <p className="mt-5 text-sm leading-relaxed text-ink-soft">
        Want your own numbers?{" "}
        <Link href="/" className="font-semibold text-blue-deep underline underline-offset-4">
          Start an anonymised shortlist
        </Link>{" "}
        or see a{" "}
        <Link href="/sample" className="font-semibold text-blue-deep underline underline-offset-4">
          sample report
        </Link>
        .
      </p>
    </div>
  );
}
