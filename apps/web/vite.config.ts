import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    {
      // Static builds (GitHub Pages demo) cannot set HTTP headers: mirror the nginx CSP.
      name: "ledgerlens-csp-meta",
      apply: "build",
      transformIndexHtml(html: string) {
        if (process.env.VITE_DEMO !== "true") return html;
        const csp =
          "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self' blob:; worker-src 'self' blob:; base-uri 'self'; form-action 'self'";
        return html.replace(
          "</title>",
          `</title>\n    <meta http-equiv="Content-Security-Policy" content="${csp}" />`,
        );
      },
    },
  ],
  // Demo builds are hosted on static paths (e.g. GitHub Pages project sites) and
  // use hash routing, so relative assets work. The live app is served at the
  // origin root with browser history routing: a relative base would make deep
  // links/reloads (e.g. /documents/<id>) request /documents/assets/... -> blank.
  base: process.env.VITE_DEMO === "true" ? "./" : "/",
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000",
      "/ready": "http://localhost:8000",
    },
  },
  build: {
    outDir: process.env.VITE_DEMO === "true" ? "dist-demo" : "dist",
    sourcemap: false,
  },
});
