import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        abyss: "#05070d",
        navy: { 900: "#080d1a", 800: "#0c1426", 700: "#111c33", 600: "#1a2846", 500: "#24365c" },
        ink: { DEFAULT: "#eef2f9", muted: "#b6c2d8", faint: "#8d9ab3" },
        gold: "#d9b45f",
        up: "#ff4d5e",
        down: "#3d8bff",
        buy: "#22c55e",
        sell: "#ff8a3d",
        warn: "#f5c451",
      },
      // 小さな画面でも読めるよう、基本の文字を一回り大きく・行間を広めにする
      fontSize: {
        xs: ["13px", { lineHeight: "1.6" }],
        sm: ["15px", { lineHeight: "1.6" }],
        base: ["16px", { lineHeight: "1.65" }],
      },
      fontFamily: {
        sans: ["var(--font-inter)", "-apple-system", "BlinkMacSystemFont", "Hiragino Sans", "Noto Sans JP", "sans-serif"],
      },
    },
  },
  plugins: [],
} satisfies Config;
