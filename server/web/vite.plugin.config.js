import { defineConfig } from "vite";

// The KeyConnect plugin for the LiteLLM admin site (design D7): a separate entry served by keyconnect-api under
// /kc-plugin/ on the LiteLLM admin host. Built into dist/kc-plugin/ after the web client (`npm run build`).
export default defineConfig({
  base: "/kc-plugin/",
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
