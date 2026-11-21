// SPDX-License-Identifier: AGPL-3.0-or-later
// The build of the web application, served by the gateway (WP-M1-16; #85, decision 12). Every
// file is emitted under /assets with a content hash; nothing is loaded from another origin.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    assetsDir: "assets",
    // No inline script or style: the content security policy allows only the page's own files.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    sourcemap: false,
  },
});
