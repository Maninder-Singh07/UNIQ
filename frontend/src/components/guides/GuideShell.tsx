import type { Metadata } from "next";
import Link from "next/link";
import { SITE_URL } from "@/lib/site";

/**
 * Shared shell for UniQ SEO guides (27 Dec 2026).
 * One brand suffix only: the root layout template appends "· UniQ",
 * so guide titles here never carry their own suffix. Canonical is
 * self-referencing, no trailing slash. JSON-LD is Article +
 * FAQPage + BreadcrumbList only; no Review/rating schema, no
 * admission-chance claims. FAQ text must match the on-page FAQ.
 */

export const GUIDES_CHECKED = "2026-12-27";

export interface GuideFaq {
  q: string;
  a: string;
}

export interface GuideSource {
  label: string;
  url: string;
}

export function guideMetadata(
  slug: string,
  title: string,
  description: string
): Metadata {
  const canonical = `${SITE_URL}/guides/${slug}`;
  return {
    title,
    description,
    alternates: { canonical },
    openGraph: {
      type: "article",
      title,
      description,
      url: canonical,
      modifiedTime: GUIDES_CHECKED,
    },
    twitter: { title, description },
  };
}

export function GuideShell({
  slug,
  headline,
  breadcrumbName,
  faqs,
  sources,
  children,
}: {
  slug: string;
  headline: string;
  breadcrumbName: string;
  faqs: GuideFaq[];
  sources: GuideSource[];
  children: React.ReactNode;
}) {
  const canonical = `${SITE_URL}/guides/${slug}`;
  const jsonLd = [
    {
      "@context": "https://schema.org",
      "@type": "Article",
      headline,
      dateModified: GUIDES_CHECKED,
      author: { "@type": "Organization", name: "UniQ" },
      publisher: {
        "@type": "Organization",
        name: "UniQ",
        url: SITE_URL,
      },
      mainEntityOfPage: canonical,
    },
    {
      "@context": "https://schema.org",
      "@type": "FAQPage",
      mainEntity: faqs.map((f) => ({
        "@type": "Question",
        name: f.q,
        acceptedAnswer: { "@type": "Answer", text: f.a },
      })),
    },
    {
      "@context": "https://schema.org",
      "@type": "BreadcrumbList",
      itemListElement: [
        { "@type": "ListItem", position: 1, name: "Home", item: SITE_URL },
        {
          "@type": "ListItem",
          position: 2,
          name: "Guides",
          item: `${SITE_URL}/guides`,
        },
        {
          "@type": "ListItem",
          position: 3,
          name: breadcrumbName,
          item: canonical,
        },
      ],
    },
  ];
  return (
    <article className="panel mx-auto min-w-0 max-w-3xl space-y-5 p-5 leading-relaxed sm:p-10">
      {jsonLd.map((block, i) => (
        <script
          key={i}
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(block) }}
        />
      ))}
      <nav aria-label="Breadcrumb" className="text-xs text-ink-faint">
        <Link href="/" className="underline underline-offset-2">Home</Link>
        {" / "}
        <Link href="/guides" className="underline underline-offset-2">Guides</Link>
        {" / "}
        <span aria-current="page">{breadcrumbName}</span>
      </nav>
      {children}
      <section>
        <h2 className="font-serif text-xl font-semibold">
          Sources, checked 27 Dec 2026
        </h2>
        <ul className="mt-2 list-disc space-y-2 pl-5 text-sm">
          {sources.map((s) => (
            <li key={s.url}>
              <a
                href={s.url}
                target="_blank"
                rel="noopener noreferrer"
                className="break-words font-semibold text-blue-deep underline underline-offset-2"
              >
                {s.label}
              </a>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-sm text-ink-soft">
          Confirm every fee and rule on the official programme, mission
          or government page before paying. Figures change each year.
          UniQ (Uni + Q) is a free beta for students worldwide. It does
          not guarantee admission or a visa.
        </p>
      </section>
      <section>
        <h2 className="font-serif text-xl font-semibold">FAQ</h2>
        <div className="mt-2 space-y-4">
          {faqs.map((f) => (
            <div key={f.q}>
              <h3 className="font-semibold">{f.q}</h3>
              <p className="mt-1 text-ink-soft">{f.a}</p>
            </div>
          ))}
        </div>
      </section>
    </article>
  );
}

export function GuideTable({
  head,
  rows,
}: {
  head: string[];
  rows: string[][];
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[520px] border-collapse text-left text-sm">
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col" className="border border-line p-2.5 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className="border border-line p-2.5 align-top">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function GuideLinks() {
  return (
    <p>
      Next:{" "}
      <Link href="/guides/masters-in-germany-cost" className="font-semibold text-blue-deep underline underline-offset-2">
        Masters in Germany cost in rupees
      </Link>
      {", "}
      <Link href="/guides/germany-vs-uk-cs-masters-cost" className="font-semibold text-blue-deep underline underline-offset-2">
        Germany vs UK: which fits a 25 lakh budget
      </Link>
      {", "}
      <Link href="/guides/blocked-account-germany" className="font-semibold text-blue-deep underline underline-offset-2">
        Blocked account Germany explained
      </Link>
      {". See a "}
      <Link href="/sample" className="font-semibold text-blue-deep underline underline-offset-2">
        sample report
      </Link>
      {" or "}
      <Link href="/" className="font-semibold text-blue-deep underline underline-offset-2">
        start an anonymised shortlist
      </Link>
      {". Free beta, no real documents, no admission or visa promise."}
    </p>
  );
}
