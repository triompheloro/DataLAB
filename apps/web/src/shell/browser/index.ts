// SPDX-License-Identifier: AGPL-3.0-or-later
// The workspace browser's screens (WP-M1-17): the root of a workspace and its folders.
import { SCREENS } from "../routes.js";
import { WorkspaceBrowser } from "./WorkspaceBrowser.js";

SCREENS.set("workspace", WorkspaceBrowser);
SCREENS.set("folder", WorkspaceBrowser);
