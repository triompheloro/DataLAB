// SPDX-License-Identifier: AGPL-3.0-or-later
import "../src/fonts.css";
import "../src/tokens.css";
import "../src/base.css";
import "./gallery.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { Gallery, PAGES, type PageName } from "./Gallery.js";

// The page and theme come from the address, so that each can be opened, tested and compared:
// `?page=controls&theme=dark`.
const parameters = new URLSearchParams(window.location.search);
const theme = parameters.get("theme") === "dark" ? "dark" : "light";
const asked = parameters.get("page");
const page: PageName = PAGES.find((each) => each.name === asked)?.name ?? "foundations";
document.documentElement.dataset.theme = theme;
if (parameters.get("density") === "comfortable") {
  document.documentElement.dataset.density = "comfortable";
}

const root = document.getElementById("root");
if (root !== null) {
  createRoot(root).render(
    <StrictMode>
      <Gallery page={page} theme={theme} />
    </StrictMode>,
  );
}
