import type { Config } from "tailwindcss";

// "Highlighter" design system: a student's planner page.
// Navy ink on cool paper, a blue pen for actions, a yellow highlighter for what matters, red pen for exams and overdue.
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#F3F4F7",
        ink: { DEFAULT: "#18203A", soft: "#5B6478", faint: "#8A92A6" },
        rule: { DEFAULT: "#DDE1EA", soft: "#EBEEF3" },
        hi: { DEFAULT: "#FFE14D", soft: "#FFF3B0", deep: "#E8C300" },
        redpen: { DEFAULT: "#D93A2B", soft: "#FCE9E6" },
        // Pen blue. Kept under the name "brand" so every existing brand-* class picks it up.
        brand: {
          50: "#EEF1FC",
          100: "#DDE3F9",
          200: "#BAC6F2",
          300: "#8E9FE6",
          400: "#5D74D9",
          500: "#3652CF",
          600: "#2440C9",
          700: "#1C33A3",
          800: "#172A82",
          900: "#132266",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "sans-serif"],
        display: ["var(--font-display)", "var(--font-sans)", "sans-serif"],
      },
      boxShadow: {
        lift: "0 1px 0 rgba(24,32,58,0.04), 0 8px 24px -12px rgba(24,32,58,0.18)",
        pop: "0 24px 60px -20px rgba(24,32,58,0.45)",
      },
      keyframes: {
        pop: { from: { opacity: "0", transform: "translateY(6px) scale(0.98)" }, to: { opacity: "1", transform: "none" } },
        fade: { from: { opacity: "0" }, to: { opacity: "1" } },
      },
      animation: {
        pop: "pop 180ms cubic-bezier(.2,.8,.2,1)",
        fade: "fade 150ms ease-out",
      },
    },
  },
  plugins: [],
};
export default config;
