import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// عنوان الخادم الخلفي في وضع التطوير؛ يمكن تغييره عبر متغير البيئة WAKIL_API_TARGET
// مثال (PowerShell): $env:WAKIL_API_TARGET="http://127.0.0.1:8010"; npm run dev
const apiTarget = process.env.WAKIL_API_TARGET || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: "127.0.0.1",
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
  },
});
