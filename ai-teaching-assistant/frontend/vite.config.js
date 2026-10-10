import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // REST API: /api/... → http://localhost:8000/api/...  (NO rewrite — keep /api prefix)
      "/api": {
        target:       "http://localhost:8000",
        changeOrigin: true,
      },
      // Audio transcription: /audio/... → http://localhost:8000/audio/...
      "/audio": {
        target:       "http://localhost:8000",
        changeOrigin: true,
      },
      // WebSocket v2: /ws/... → ws://localhost:8000/ws/...
      "/ws": {
        target:       "ws://localhost:8000",
        ws:           true,
        changeOrigin: true,
      },
    },
  },
});
