/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./dashboard/templates/**/*.html", "./dashboard/static/js/**/*.js"],
  theme: {
    extend: {
      colors: {
        ink: "#020617",
        panel: "#0f172a",
        signal: "#22d3ee",
      },
    },
  },
  plugins: [],
};
