/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        // Handwritten-style font for scrapbook headings (Section 8)
        kalam: ['"Kalam"', "cursive"],
        sans:  ["Inter", "ui-sans-serif", "system-ui"],
      },
      colors: {
        kraft: {
          50:  "#fdf8f0",
          100: "#f5e6c8",
          200: "#e8c98a",
          300: "#d4a853",
          400: "#b8872b",
          500: "#8b6318",
        },
        tape: "#f0d080",
      },
      boxShadow: {
        scrapbook: "3px 4px 12px rgba(0,0,0,0.18), 1px 2px 4px rgba(0,0,0,0.10)",
        pin:       "0 2px 6px rgba(0,0,0,0.3)",
      },
      backgroundImage: {
        // Subtle paper texture via CSS gradient
        paper: "repeating-linear-gradient(0deg, transparent, transparent 27px, #e8d8b8 28px)",
      },
    },
  },
  plugins: [],
};
