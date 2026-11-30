import { readFileSync } from "node:fs";
import path from "node:path";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API the development server sends `/api/` to: `indijobhunter api` listens there by default.
const apiAddress = process.env.INDIJOBHUNTER_API_URL ?? "http://127.0.0.1:8000";

// The app's version, which a release moves here and in pyproject.toml together: the menu shows it.
const appVersion: string = JSON.parse(readFileSync(path.resolve(import.meta.dirname, "package.json"), "utf-8")).version;

export default defineConfig({
  plugins: [react(), tailwindcss()],
  define: { __APP_VERSION__: JSON.stringify(appVersion) },
  resolve: {
    alias: { "@": path.resolve(import.meta.dirname, "./src") },
  },
  server: {
    // The API behind the interface's address, as the deployment's proxy serves it
    // (web/nginx/default.conf): the session's cookie belongs to this one address.
    proxy: { "/api": { target: apiAddress, rewrite: (path) => path.replace(/^\/api/, "") } },
  },
  build: {
    // Every asset stays a file of this origin (no `data:` URL), as the Content-Security-Policy
    // of the deployment requires (web/nginx/).
    assetsInlineLimit: 0,
    rolldownOptions: {
      output: {
        // The libraries in chunks of their own: they change far less often than the pages, so a
        // deployment leaves them cached in the browser.
        codeSplitting: {
          groups: [
            { name: "react", test: /[\\/]node_modules[\\/](react|react-dom|react-router|scheduler)[\\/]/, priority: 3 },
            { name: "vendor", test: /[\\/]node_modules[\\/]/, priority: 1 },
          ],
        },
      },
    },
  },
});
