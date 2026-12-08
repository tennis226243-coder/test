import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        abyss: "#05070d",
        navy: { 900: "#080d1a", 800: "#0c1426", 700: "#111c33", 600: "#1a2846", 500: "#24365c" },
        ink: { DEFAULT: "#e8edf6", muted: "#8b9ab5", faint: "#5b6984" },
        gold: "#d6b25e",
        up: "#ff4d5e",
        down: "#3d8bff",
        buy: "#22c55e",
        sell: "#ff8a3d",
        warn: "#f5c451",
      },
      fontFamily: {
        sans: ["-apple-system", "BlinkMacSystemFont", "Hiragino Sans", "Noto Sans JP", "sans-serif"],
      },
    },
  },
  plugins: [],
} satisfies Config;
