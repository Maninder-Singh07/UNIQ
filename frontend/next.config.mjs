/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Guard scan: never ship browser source maps in production.
  productionBrowserSourceMaps: false,
  async headers() {
    return [{ source: "/:path*", headers: [
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "X-Frame-Options", value: "SAMEORIGIN" },
      { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
    ]}];
  },
  images: {
    remotePatterns: [
      { protocol: "https", hostname: "www.google.com" },
      { protocol: "https", hostname: "upload.wikimedia.org" },
      { protocol: "https", hostname: "commons.wikimedia.org" },
    ],
  },
  async rewrites() {
    // Proxy API calls to the FastAPI backend so the browser only ever
    // talks to one origin (no CORS issues in production behind a proxy).
    // Server-only API_ORIGIN wins: NEXT_PUBLIC_* names invite leaking the
    // backend URL into the browser bundle. Baked at build time — set
    // API_ORIGIN on the host BEFORE building (redeploy to change it).
    const api = (
      process.env.API_ORIGIN ??
      process.env.NEXT_PUBLIC_API_URL ??
      "http://127.0.0.1:8000"
    ).replace(/\/$/, "");
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
};

export default nextConfig;
