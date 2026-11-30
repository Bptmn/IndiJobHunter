// The interface's tests: what calls the API, against a fake API (src/test/), in a browser-like
// document. The design is not tested.
import { defineConfig, mergeConfig } from "vitest/config";

import viteConfig from "./vite.config.ts";

export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: "jsdom",
      setupFiles: ["src/test/setup.ts"],
    },
  }),
);
