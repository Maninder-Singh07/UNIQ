import type { Config } from "tailwindcss";

/**
 * "Compass Midnight" — cinematic dark identity.
 * Layered deep-space ground (violet/cyan light pools painted in
 * globals.css), frosted-glass cards, one indigo→violet→cyan gradient
 * for primary action, amber/green/red kept strictly functional.
 *
 * NOTE: token NAMES are kept from the light theme (paper/card/blue/…)
 * so every screen restyles without structural edits — only the VALUES
 * changed. `font-serif` now maps to Space Grotesk (display), `font-sans`
 * to Inter.
 */
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#F5F0E6",
        card: "#FFFFFF",
        line: { DEFAULT: "#E4DCCF", strong: "#C8BBA3" },
        ink: { DEFAULT: "#1C1917", soft: "#44403C", faint: "#665E55" },
        blue: { DEFAULT: "#7A6234", deep: "#5F4C26", wash: "#F1E8D2" },
        amber: { DEFAULT: "#92400E", wash: "#FEF3C7" },
        green: { DEFAULT: "#166534", wash: "#DCFCE7" },
        red: { DEFAULT: "#991B1B", wash: "#FEE2E2" },
      },
      fontFamily: {
        serif: ["var(--font-serif)", "system-ui", "sans-serif"],
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
      },
      boxShadow: {
        card: "0 1px 2px rgba(28,25,23,0.05)",
        raised: "0 6px 20px rgba(28,25,23,0.08)",
        tray: "0 -4px 16px rgba(28,25,23,0.08)",
        glow: "none",
      },
      maxWidth: { shell: "1120px" },
      keyframes: {
        drift: {
          "0%, 100%": { transform: "translate3d(0,0,0) scale(1)" },
          "50%": { transform: "translate3d(4%, -3%, 0) scale(1.08)" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-400px 0" },
          "100%": { backgroundPosition: "400px 0" },
        },
        rise: {
          from: { opacity: "0", transform: "translateY(10px)" },
          // MUST end at `none`, not translateY(0): with fill-mode `both` a
          // retained transform creates a permanent stacking context that
          // traps dropdown z-indexes beneath later siblings.
          to: { opacity: "1", transform: "none" },
        },
      },
      animation: {
        drift: "drift 16s ease-in-out infinite",
        "drift-slow": "drift 24s ease-in-out infinite reverse",
        shimmer: "shimmer 1.6s linear infinite",
        rise: "rise .45s cubic-bezier(0.22,0.7,0.3,1) both",
      },
    },
  },
  plugins: [],
};
export default config;
