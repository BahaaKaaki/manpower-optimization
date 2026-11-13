import { readFileSync } from "node:fs";

import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const packageJson = JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as { version: string };

const API_TARGET = "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  // Shown in the sidebar and the guide, so a screenshot says which build it came from.
  define: {
    __APP_VERSION__: JSON.stringify(packageJson.version),
  },
  server: {
    fs: {
      allow: [".."],
    },
    host: "127.0.0.1",
    port: 5174,
    strictPort: true,
    proxy: {
      // Same paths the React client calls with `VITE_API_BASE` unset in dev (same-origin relative URLs).
      "/health": { target: API_TARGET, changeOrigin: true },
      "/auth": { target: API_TARGET, changeOrigin: true },
      "/assumptions": { target: API_TARGET, changeOrigin: true },
      "/workbooks": { target: API_TARGET, changeOrigin: true },
      "/model": { target: API_TARGET, changeOrigin: true },
      "/optimization": { target: API_TARGET, changeOrigin: true },
      "/exports": { target: API_TARGET, changeOrigin: true },
      "/bu": { target: API_TARGET, changeOrigin: true },
      "/scenarios": { target: API_TARGET, changeOrigin: true },
    },
  },
});
