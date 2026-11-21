// SPDX-License-Identifier: AGPL-3.0-or-later
// The components gallery (WP-M1-15): every component in every state, both themes, and the
// measured contrast. Served for the browser tests; never part of the application.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  root: "gallery",
  plugins: [react()],
  server: { host: "127.0.0.1", port: 4310, strictPort: true },
  preview: { host: "127.0.0.1", port: 4310, strictPort: true },
  build: { outDir: "../../../target/gallery", emptyOutDir: true },
});
