// SPDX-License-Identifier: AGPL-3.0-or-later
// Security rule set of the "Static analysis" check (ci-cd.md; application-security.md,
// "Supply chain"). Run by `just static-analysis`; a finding is fixed or recorded inline with
// an eslint-disable comment that gives the reason.
import { defineConfig } from "eslint/config";
import security from "eslint-plugin-security";
import tseslint from "typescript-eslint";

import main from "./eslint.config.js";

export default defineConfig([
  { ignores: main[0].ignores },
  { files: ["**/*.{js,mjs,ts,tsx}"], languageOptions: { parser: tseslint.parser } },
  security.configs.recommended,
]);
