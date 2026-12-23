import defaultColors from "tailwindcss/colors";
import plugin from "tailwindcss/plugin";

// Tinted families used for badges, notices and buttons. Each shade is a CSS variable so the
// dark theme can swap the scale in one place (no dark: variants in components). Neutral
// families (slate, gray, white, black) stay fixed: they paint the always-dark video/console frames.
const THEMED_FAMILIES = ["emerald", "amber", "red", "rose", "indigo", "sky", "blue", "teal", "violet"];
const SHADES = ["50", "100", "200", "300", "400", "500", "600", "700", "800", "900", "950"];
// Dark theme: light tints become deep backgrounds and deep text becomes light. 400-600 stay
// so solid buttons with white text keep their contrast.
const DARK_SHADE = {
  50: "950", 100: "900", 200: "800", 300: "700", 400: "400", 500: "500",
  600: "600", 700: "300", 800: "200", 900: "100", 950: "50",
};

const hexToRgb = (hex) => {
  const n = parseInt(hex.slice(1), 16);
  return `${(n >> 16) & 255} ${(n >> 8) & 255} ${n & 255}`;
};

const themedColors = Object.fromEntries(
  THEMED_FAMILIES.map((family) => [
    family,
    Object.fromEntries(SHADES.map((shade) => [shade, `rgb(var(--c-${family}-${shade}) / <alpha-value>)`])),
  ])
);

const paletteVariables = plugin(({ addBase }) => {
  const light = {};
  const dark = {};
  for (const family of THEMED_FAMILIES) {
    for (const shade of SHADES) {
      light[`--c-${family}-${shade}`] = hexToRgb(defaultColors[family][shade]);
      dark[`--c-${family}-${shade}`] = hexToRgb(defaultColors[family][DARK_SHADE[shade]]);
    }
  }
  addBase({ ":root": light, "html.dark": dark });
});

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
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
        ...themedColors,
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
  plugins: [paletteVariables],
};
