import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

/**
 * Served at /sitemap.xml. Only the stable main routes are listed:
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
    {
      url: `${SITE_URL}/results`,
      changeFrequency: "monthly",
      priority: 0.6,
    },
    {
      url: `${SITE_URL}/compare`,
      changeFrequency: "monthly",
      priority: 0.5,
    },
  ];
}
