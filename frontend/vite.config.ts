import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const backend = process.env.NQDJ_BACKEND ?? process.env.JEVDJ_BACKEND ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: backend, changeOrigin: true, ws: true, rewrite: (p) => p.replace(/^\/api/, "") },
    },
  },
});
