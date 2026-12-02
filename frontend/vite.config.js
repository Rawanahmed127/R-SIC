import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The Flask backend runs on :5000; /api calls are proxied during `npm run dev`.
export default defineConfig({
  plugins: [react()],
  build: { minify: false },
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:5000" } },
});
