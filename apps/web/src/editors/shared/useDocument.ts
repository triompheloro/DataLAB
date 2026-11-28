// SPDX-License-Identifier: AGPL-3.0-or-later
// The document store as React sees it: opened with the editor and closed with it, its status and
// the people present as values that re-render the editor (WP-M1-39; #166).
import { useEffect, useRef, useState, useSyncExternalStore } from "react";

import {
  type Access,
  type DocumentStore,
  openDocument,
  type Person,
  type Status,
} from "../../doc/index.js";

export interface OpenedDocument {
  readonly store: DocumentStore | null;
  /** The document could not be opened at all (the document core or the profile did not load). */
  readonly failed: boolean;
}

/**
 * Opens the document of `kind` while the editor is shown; closes it when the editor goes. The
 * access asked for is the one at the time of opening: a permission changed afterwards is the
 * store's to report (`permissionLost`), and opening the document again would lose that.
 */
export function useDocument(
  documentId: string | null,
  kind: string,
  access: Access,
): OpenedDocument {
  const [opened, setOpened] = useState<OpenedDocument & { id: string | null }>({
    id: documentId,
    store: null,
    failed: false,
  });
  const asked = useRef(access);
  asked.current = access;
  useEffect(() => {
    if (documentId === null) return undefined;
    let wanted = true;
    let store: DocumentStore | null = null;
    openDocument(documentId, kind, asked.current).then(
      (found) => {
        if (wanted) {
          store = found;
          setOpened({ id: documentId, store: found, failed: false });
        } else {
          found.close();
        }
      },
      () => {
        if (wanted) setOpened({ id: documentId, store: null, failed: true });
      },
    );
    return () => {
      wanted = false;
      store?.close();
    };
  }, [documentId, kind]);
  // The store of another document is not handed to this one while it opens.
  return opened.id === documentId ? opened : { store: null, failed: false };
}

const NEVER = (): (() => void) => () => undefined;
const NONE: Status = Object.freeze({
  connection: "connecting",
  access: "write",
  readOnly: false,
  permissionLost: false,
  saved: true,
  reason: null,
  discarded: null,
  storageFailed: false,
  epoch: 0,
});

/** The store's status, as a value. */
export function useStatus(store: DocumentStore | null): Status {
  return useSyncExternalStore(
    store === null ? NEVER : (listener) => store.subscribe(listener),
    () => store?.status ?? NONE,
  );
}

/** The other people present in the document, with their selections. */
export function usePeople(store: DocumentStore | null): Person[] {
  const [people, setPeople] = useState<Person[]>([]);
  useEffect(() => {
    if (store === null) return undefined;
    const refresh = () => {
      setPeople(store.people());
    };
    refresh();
    return store.subscribePresence(refresh);
  }, [store]);
  return people;
}

/** A number that changes with every change of the document, local or remote: the editor reads
 * the content again when it does. */
export function useContent(store: DocumentStore | null): number {
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    if (store === null) return undefined;
    setRevision((current) => current + 1);
    return store.observe(() => {
      setRevision((current) => current + 1);
    });
  }, [store]);
  return revision;
}
