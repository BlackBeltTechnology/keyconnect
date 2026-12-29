import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The KeyConnect plugin for the LiteLLM admin site (design D7): a separate entry served by keyconnect-api under
// /kc-plugin/ on the LiteLLM admin host. Built into dist/kc-plugin/ after the web client (`npm run build`).
export default defineConfig({
  base: "/kc-plugin/",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "dist/kc-plugin",
    emptyOutDir: true,
    target: "es2022",
    rollupOptions: {
      input: { index: "plugin.html" },
      output: { entryFileNames: "js/[name]-[hash].js", chunkFileNames: "js/[name]-[hash].js", assetFileNames: "assets/[name]-[hash][extname]" },
    },
  },
});
