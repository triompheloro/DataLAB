// SPDX-License-Identifier: AGPL-3.0-or-later
// What the frame uses from the shell, handed to it instead of imported (an editor does not import
// the shell, repository.md): the Share dialog, which the shell owns (SCR-SHELL-05).
import { type ComponentType, createContext, useContext } from "react";

import type { EditorObject } from "./useObject.js";

export interface ShareProps {
  object: EditorObject;
  workspace: { id: string; name: string; personal: boolean };
  onClose: () => void;
}

export interface EditorServices {
  readonly Share: ComponentType<ShareProps>;
}

export const EditorServicesContext = createContext<EditorServices | null>(null);

export function useEditorServices(): EditorServices | null {
  return useContext(EditorServicesContext);
}
