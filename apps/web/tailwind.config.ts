import type { Config } from "tailwindcss";

/**
 * Broadcast-operations dark theme.
 *
 * Series colours are the validated categorical palette (see lib/viz.ts and
 * docs/architecture.md) — do not add hues here without re-running the palette
 * validator against the chart surface.
 */
const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./features/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        plane: "#111721",
        surface: {
          DEFAULT: "#18202B",
          raised: "#212B38",
          overlay: "#2B3644",
        },
        hairline: "#2C3745",
        edge: "#3D4A5C",
        ink: {
          DEFAULT: "#F3F7FC",
          secondary: "#B8C4D4",
          muted: "#8D9BAE",
          faint: "#677484",
        },
        accent: {
          DEFAULT: "#38BDF8",
          soft: "#0EA5E9",
          deep: "#0369A1",
        },
        state: {
          live: "#F43F5E",
          good: "#22C55E",
          warn: "#F59E0B",
          serious: "#FB923C",
          critical: "#EF4444",
          idle: "#64748B",
          busy: "#38BDF8",
        },
        series: {
          1: "#0284C7",
          2: "#EA580C",
          3: "#0D9488",
          4: "#A16207",
          5: "#DB2777",
          6: "#16A34A",
          7: "#8B5CF6",
          8: "#E11D48",
        },
        sentiment: {
          positive: "#0284C7",
          neutral: "#64748B",
          negative: "#E11D48",
        },
      },
      fontFamily: {
        sans: [
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "Helvetica Neue",
          "sans-serif",
        ],
        mono: [
          "ui-monospace",
          "SFMono-Regular",
          "Cascadia Code",
          "Consolas",
          "Liberation Mono",
          "monospace",
        ],
      },
      fontSize: {
        "2xs": ["0.6875rem", { lineHeight: "1rem", letterSpacing: "0.02em" }],
      },
      boxShadow: {
        panel: "0 1px 0 0 rgba(255,255,255,0.06) inset, 0 8px 24px -12px rgba(0,0,0,0.7)",
        pop: "0 16px 48px -16px rgba(0,0,0,0.85)",
        // Buttons carry a top sheen plus a shallow drop so they read as raised
        // against the panel rather than as flat colour fields.
        btn: "inset 0 1px 0 0 rgba(255,255,255,0.14), 0 1px 2px 0 rgba(0,0,0,0.45)",
        "btn-accent":
          "inset 0 1px 0 0 rgba(255,255,255,0.22), 0 4px 14px -4px rgba(56,189,248,0.5)",
        "btn-danger":
          "inset 0 1px 0 0 rgba(255,255,255,0.10), 0 4px 14px -6px rgba(239,68,68,0.45)",
      },
      keyframes: {
        pulseDot: {
          "0%, 100%": { opacity: "1", transform: "scale(1)" },
          "50%": { opacity: "0.45", transform: "scale(0.82)" },
        },
        slideIn: {
          from: { opacity: "0", transform: "translateY(-4px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
      },
      animation: {
        "pulse-dot": "pulseDot 1.6s ease-in-out infinite",
        "slide-in": "slideIn 160ms ease-out",
      },
    },
  },
  plugins: [],
};

export default config;
