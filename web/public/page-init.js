// Before the first paint: the theme (same rule as src/lib/theme.ts). A file rather than an inline
// script, so the Content-Security-Policy can allow scripts from this origin only.
try {
  var theme = localStorage.getItem("indijobhunter.theme");
  var dark = theme === "dark" || (theme !== "light" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
} catch (error) {
  document.documentElement.classList.toggle("dark", matchMedia("(prefers-color-scheme: dark)").matches);
}
