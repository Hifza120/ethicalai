/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        parchment:  "#F5F0E8",
        forest:     "#1A4A42",
        sage:       "#2E7D6B",
        mint:       "#5DCAA5",
        foam:       "#E1F5EE",
        ink:        "#2C3A35",
        stone:      "#C8BCA8",
        terra:      "#D85A30",
        copper:     "#B87333",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        serif: ["Georgia", "serif"],
        mono: ["JetBrains Mono", "monospace"],
      },
    },
  },
  plugins: [],
}