import { defineConfig } from "vite";

export default defineConfig({
  root: process.cwd(),
  base: "/assets/",
  publicDir: false,
  build: {
    outDir: "frontend/assets",
    assetsDir: ".",
    emptyOutDir: true,
    rollupOptions: {
      input: "frontend/src/local-intake.js",
      output: {
        entryFileNames: "local-intake.js",
        chunkFileNames: "[name]-[hash].js",
      },
    },
  },
  worker: { format: "es" },
});
