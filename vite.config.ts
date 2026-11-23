import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = `http://127.0.0.1:${process.env.LOCALREEL_PORT ?? 8790}`;

export default defineConfig({
  root: "src/ui",
  plugins: [react()],
  build: { outDir: "../../dist/ui", emptyOutDir: true },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      // Trailing slashes matter: a bare "/api" prefix would also swallow the UI's own /api.ts module.
      "/api/": { target: backend, changeOrigin: true },
      "/files/": { target: backend, changeOrigin: true },
      "/hf-runtime.js": { target: backend, changeOrigin: true },
    },
  },
});
