import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "./", // relative asset URLs; index.html's <base href="/"> anchors them on nested SPA paths
  plugins: [react()],
  server: {
    // `npm --prefix frontend run dev` talks to the FastAPI backend on :8000
    proxy: { "/api": "http://localhost:8000" },
  },
  build: {
    outDir: "../backend/static",
    emptyOutDir: true,
  },
});
