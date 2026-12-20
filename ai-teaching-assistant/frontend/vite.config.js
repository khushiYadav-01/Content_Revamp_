import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev`      → real backend on :8000
// `npm run dev:demo` → demo backend (backend/scripts/demo_server.py) on :8010
export default defineConfig(({ mode }) => {
  const backend = mode === "demo" ? "localhost:8010" : "localhost:8000";
  return {
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // REST API: /api/... → http://localhost:8000/api/...  (NO rewrite — keep /api prefix)
      "/api": {
        target:       `http://${backend}`,
        changeOrigin: true,
      },
      // Audio transcription: /audio/... → http://localhost:8000/audio/...
      "/audio": {
        target:       `http://${backend}`,
        changeOrigin: true,
      },
      // WebSocket v2: /ws/... → ws://localhost:8000/ws/...
      "/ws": {
        target:       `ws://${backend}`,
        ws:           true,
        changeOrigin: true,
      },
    },
  },
};
});
