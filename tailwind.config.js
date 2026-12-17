/** @type {import('tailwindcss').Config} */
export default {
  content: ["./src/client/**/*.{html,ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        display: ["'Plus Jakarta Sans'", "system-ui", "sans-serif"],
        serif: ["'Plus Jakarta Sans'", "'Inter'", "system-ui", "sans-serif"],
        sans: ["'Inter'", "system-ui", "sans-serif"],
        mono: ["'JetBrains Mono'", "monospace"],
      },
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        elevated: "var(--bg-elevated)",
        selected: "var(--bg-selected)",
        primary: "var(--text-primary)",
        secondary: "var(--text-secondary)",
        muted: "var(--text-muted)",
        subtle: "var(--border-subtle)",
        strong: "var(--border-strong)",
        focus: "var(--border-focus)",
        accent: {
          DEFAULT: "var(--accent-primary)",
          hover: "var(--accent-hover)",
        },
        velocity: {
          subtle: "var(--metric-velocity-bg)",
          DEFAULT: "var(--metric-velocity-text)",
          border: "var(--metric-velocity-border)",
        },
        engagement: {
          subtle: "var(--metric-engagement-bg)",
          DEFAULT: "var(--metric-engagement-text)",
          border: "var(--metric-engagement-border)",
        },
        ai: {
          subtle: "var(--badge-ai-bg)",
          DEFAULT: "var(--badge-ai-text)",
          border: "var(--badge-ai-border)",
        },
        highlight: "var(--highlight-mark)",
      },
    },
  },
  plugins: [],
};
