// Before the first paint: the theme (same rule as src/lib/theme.ts) and the page's language (as
// src/i18n/index.ts reads it, English by default). A file rather than an inline script, so the
// Content-Security-Policy can allow scripts from this origin only.
try {
  var theme = localStorage.getItem("indijobhunter.theme");
  var dark = theme === "dark" || (theme !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
  document.documentElement.lang = localStorage.getItem("indijobhunter.language") === "fr" ? "fr" : "en";
} catch (error) {
  document.documentElement.classList.toggle("dark", matchMedia("(prefers-color-scheme: dark)").matches);
}
