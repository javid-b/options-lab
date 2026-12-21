import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// The phone interface. It shares the data layer (API client, account store, formatting) and the chart
// components with the desktop app in ../frontend/src, so both show the same numbers from the same API.
const shared = fileURLToPath(new URL("../frontend/src", import.meta.url));

export default defineConfig({
  base: "/m/",
  plugins: [react()],
  resolve: {
    alias: { "@shared": shared },
    // shared files live outside this folder: always use this app's single copy of these packages
    dedupe: ["react", "react-dom", "react-router-dom", "recharts"],
  },
  server: { port: 5174, proxy: { "/api": "http://127.0.0.1:8000" }, fs: { allow: [".."] } },
  build: { outDir: "dist", chunkSizeWarningLimit: 1500 },
});
