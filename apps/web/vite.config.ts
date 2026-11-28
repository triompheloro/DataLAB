// SPDX-License-Identifier: AGPL-3.0-or-later
// The build of the web application, served by the gateway (WP-M1-16; #85, decision 12). Every
// file is emitted under /assets with a content hash; nothing is loaded from another origin.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The test-only `scratch` document editor is in the bundle only when the build is a test build:
// DL_TEST_KINDS=scratch (the build argument of the images, #158, decision 20; WP-M1-39). The
// value replaces `import.meta.env.VITE_DL_SCRATCH` while building, so that the import behind it
// is removed from every other build, whose bundle then holds none of the editor.
const scratch = process.env["DL_TEST_KINDS"] === "scratch" ? "on" : "off";

export default defineConfig({
  plugins: [react()],
  define: { "import.meta.env.VITE_DL_SCRATCH": JSON.stringify(scratch) },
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
