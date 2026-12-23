import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    // En desarrollo (`npm run dev`) la API está en otro puerto: `broker panel` o `broker demo`.
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
