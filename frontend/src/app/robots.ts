import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

/** Served at /robots.txt. App pages are crawlable; the API proxy is not. */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/api/", "/results", "/compare"],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
