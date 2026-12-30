import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Relative base keeps every asset and API call under Home Assistant Ingress,
// whose path prefix can change between sessions and Home Assistant releases.
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8099",
    },
  },
});
