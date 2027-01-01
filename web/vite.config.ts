import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // Relative, so the site works under any folder (GitHub Pages serves it from /devagent/).
  base: "./",
  plugins: [react()],
  // Monaco is one large chunk, loaded only when a diff is shown.
  build: { chunkSizeWarningLimit: 4000 },
  test: { environment: "jsdom", include: ["{src,scripts}/**/*.test.{ts,tsx}"] },
});
