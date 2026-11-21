// SPDX-License-Identifier: AGPL-3.0-or-later
import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import jsxA11y from "eslint-plugin-jsx-a11y-x";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

import datalab from "./tools/lint/eslint-plugin-datalab.js";

export default defineConfig([
  {
    ignores: [
      "**/node_modules/",
      "**/dist/",
      ".toolchains/",
      ".venv/",
      "target/",
      // Negative fixtures: tools/lint/selftest.py lints them on purpose and expects failures.
      "tools/lint/fixtures/",
    ],
  },
  js.configs.recommended,
  tseslint.configs.strict,
  {
    // Type-aware rules for the TypeScript workspace (conventions.md, "TypeScript and React").
    files: ["apps/*/**/*.{ts,tsx}", "packages/*/**/*.{ts,tsx}"],
    extends: [tseslint.configs.strictTypeCheckedOnly],
    languageOptions: {
      parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname },
    },
  },
  {
    // Accessibility and hook rules for components (conventions.md, "TypeScript and React").
    files: ["**/*.tsx"],
    extends: [jsxA11y.configs.strict, reactHooks.configs["recommended-latest"]],
  },
  {
    // Repository tools run under Node.js.
    files: ["tools/**/*.{js,mjs}"],
    languageOptions: { globals: { Buffer: "readonly", console: "readonly", process: "readonly" } },
  },
  {
    files: ["**/*.{js,mjs,ts,tsx}"],
    plugins: { datalab },
    rules: {
      "datalab/module-boundaries": "error",
      "datalab/literal-style": "error",
      "datalab/visible-text": "error",
    },
  },
]);
