import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Root-absolute assets; the entry bundle is /js/app.js (spec: static assets such as /js/app.js are public).
export default defineConfig({
  plugins: [react(), tailwindcss()], // src/lib/select-search.jsx
  build: {
    rollupOptions: { output: { entryFileNames: "js/app.js", chunkFileNames: "js/[name]-[hash].js", assetFileNames: "assets/[name]-[hash][extname]" } },
  },
  test: { environment: "jsdom", setupFiles: ["src/__tests__/setup.ts"] },
});
