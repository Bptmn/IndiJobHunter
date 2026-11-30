import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "@/app";
import { followSystemTheme } from "@/lib/theme";

import "./index.css";

// Once per page load, not per component: the theme follows the system on every page.
followSystemTheme();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
