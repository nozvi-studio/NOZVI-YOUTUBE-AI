import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  root: "src/client",
  envDir: path.resolve(import.meta.dirname, "."),
  plugins: [react()],
  build: {
    outDir: path.resolve(import.meta.dirname, "dist"),
    emptyOutDir: false,
  },
  server: {
    host: true,
    port: 5173,
    allowedHosts: ["yt.nozvi.com"],
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        xfwd: true,
      },
    },
  },
  preview: {
    allowedHosts: ["yt.nozvi.com"],
  },
});
