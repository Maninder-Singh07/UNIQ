import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

/**
 * Served at /sitemap.xml. Only the home page is listed: /results and /compare need a browser profile and have no indexable content, and
 * /university/[key] pages are data-driven (keys come from the backend),
 * so they are deliberately not guessed here — add them from the API when
 * university pages become indexable landing pages.
 */
export default function sitemap(): MetadataRoute.Sitemap {
  return [
    {
      url: `${SITE_URL}/`,
      changeFrequency: "weekly",
      priority: 1,
    },
    { url: `${SITE_URL}/universities`, changeFrequency: "weekly", priority: 0.9 },
    { url: `${SITE_URL}/ask`, changeFrequency: "weekly", priority: 0.8 },
    { url: `${SITE_URL}/sample`, changeFrequency: "monthly", priority: 0.9 },
    { url: `${SITE_URL}/for-counsellors`, changeFrequency: "monthly", priority: 0.9 },
    { url: `${SITE_URL}/privacy`, changeFrequency: "monthly", priority: 0.5 },
    {
      url: `${SITE_URL}/guides`,
      lastModified: "2026-12-27",
      changeFrequency: "monthly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/guides/masters-in-germany-cost`,
      lastModified: "2026-12-27",
      changeFrequency: "monthly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/guides/germany-vs-uk-cs-masters-cost`,
      lastModified: "2026-12-27",
      changeFrequency: "monthly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/guides/blocked-account-germany`,
      lastModified: "2026-12-27",
      changeFrequency: "monthly",
      priority: 0.8,
    },
  ];
}
