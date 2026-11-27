import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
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
