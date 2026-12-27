import type { Metadata, Viewport } from "next";
import { Fraunces, Inter } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { TopBar } from "@/components/chrome/TopBar";
import { FeedbackFloatingButton, FeedbackFooterLink } from "@/components/chrome/FeedbackButton";
import { ChatWidget } from "@/components/chat/ChatWidget";
import { BetaNote } from "@/components/ui/BetaNote";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TITLE, SITE_URL } from "@/lib/site";

const display = Fraunces({
  subsets: ["latin"],
  variable: "--font-serif",
  display: "swap",
});
const sans = Inter({ subsets: ["latin"], variable: "--font-sans", display: "swap" });

// Google Search Console (URL-prefix property for uniq-blush.vercel.app):
// verification is via the HTML meta tag. The token only exists after the
// property is created in Search Console, so it is read from the server-only
// GOOGLE_SITE_VERIFICATION env var (set it on Vercel, then redeploy — the
// tag renders as <meta name="google-site-verification" content="…">).
// It is a public verification token, not a secret; never use NEXT_PUBLIC_.
const googleSiteVerification = process.env.GOOGLE_SITE_VERIFICATION;

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: SITE_TITLE,
    template: `%s · ${SITE_NAME}`,
  },
  description: SITE_DESCRIPTION,
  applicationName: SITE_NAME,
  keywords: [
    "study abroad",
    "university eligibility",
    "university shortlist",
    "admission requirements",
    "masters abroad",
    "UniQ",
  ],
  robots: {
    index: true,
    follow: true,
    googleBot: { index: true, follow: true },
  },
  openGraph: {
    type: "website",
    siteName: SITE_NAME,
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    url: SITE_URL,
    locale: "en_IN",
    images: [
      {
        url: "/og.png",
        width: 1200,
        height: 630,
        alt: "UniQ beta — eligibility and budget first, estimates labelled",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    images: ["/og.png"],
  },
  ...(googleSiteVerification ? { verification: { google: googleSiteVerification } } : {}),
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#0D0C0A",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${display.variable} ${sans.variable}`}>
      <body>
        <Providers>
          <TopBar />
          <BetaNote variant="banner" />
          <main className="mx-auto min-h-[calc(100vh-140px)] w-full max-w-shell px-4 pb-20 pt-8 sm:px-6">
            {children}
          </main>
          <footer className="border-t border-line bg-paper">
            <div className="mx-auto flex max-w-shell flex-wrap items-start justify-between gap-x-6 gap-y-4 px-6 py-6 text-xs text-ink-faint">
              <div className="space-y-2">
                <span className="font-serif text-sm font-semibold text-ink-soft">UniQ</span>
                <BetaNote variant="footer" />
                <p>
                  Unless a programme is marked checked on its official page with a date, figures are
                  estimates. Confirm requirements, fees and deadlines on the official course page.
                  UniQ does not guarantee admission and does not arrange loans or visas.
                </p>
              </div>
              <div className="flex flex-col gap-2">
                <a href="/ask" className="font-semibold underline underline-offset-2">Ask UniQ (pilot)</a>
                <a href="/universities" className="font-semibold underline underline-offset-2">Search your own university</a>
                <a href="/sample" className="font-semibold underline underline-offset-2">Sample report</a>
                <a href="/for-counsellors" className="font-semibold underline underline-offset-2">For counsellors</a>
                <a href="/guides" className="font-semibold underline underline-offset-2">Cost guides</a>
                <a href="/guides/masters-in-germany-cost" className="font-semibold underline underline-offset-2">Masters in Germany cost</a>
                <a href="/guides/germany-vs-uk-cs-masters-cost" className="font-semibold underline underline-offset-2">Germany vs UK cost guide</a>
                <a href="/guides/blocked-account-germany" className="font-semibold underline underline-offset-2">Blocked account Germany</a>
                <a href="/privacy" className="font-semibold underline underline-offset-2">Privacy and data</a>
                <FeedbackFooterLink />
              </div>
            </div>
          </footer>
          <FeedbackFloatingButton />
          <ChatWidget />
        </Providers>
      </body>
    </html>
  );
}
