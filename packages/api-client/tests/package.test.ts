// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, it } from "vitest";

import manifest from "../package.json";

it("declares the project licence [NFR-MNT-004]", () => {
  expect(manifest.name).toBe("@datalab/api-client");
  expect(manifest.license).toBe("AGPL-3.0-or-later");
});
