import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Two builds:
//  - default: the UI served by the local engine (`reelforge ui`), written into the Python package;
//  - `--mode hosted` (Vercel): a static site in dist/ that talks to the engine on the user's computer (.env.hosted).
export default defineConfig(({ mode }) => ({
  plugins: [react(), tailwindcss()],
  build:
    mode === "hosted"
      ? { outDir: "dist", emptyOutDir: true }
      : { outDir: "../src/reelforge/webui", emptyOutDir: true },
  server: { host: "127.0.0.1", proxy: { "/api": `http://127.0.0.1:${process.env.REELFORGE_PORT ?? 8765}` } },
}));
