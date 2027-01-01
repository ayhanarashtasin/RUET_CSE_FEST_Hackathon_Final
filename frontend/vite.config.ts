import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";

const backend = "http://127.0.0.1:8001";
export default defineConfig({
  plugins: [react(), tailwind()],
  server: {
    proxy: { "/api": backend, "/events": backend, "/health": backend },
  },
});
