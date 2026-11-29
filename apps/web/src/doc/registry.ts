// SPDX-License-Identifier: AGPL-3.0-or-later
// The stores that are open in this page, so that sign-out can close them before the browser's
// copies are cleared: a store still open would write its record again after the clear (#168,
// round 2; #166, decision 11).
interface Closable {
  readonly status: { readonly connection: string };
  close(): void;
  flushed(): Promise<void>;
}

const open = new Set<Closable>();

/** Remembers `store` until it is closed. */
export function track<T extends Closable>(store: T): T {
  for (const found of open) {
    if (found.status.connection === "closed") open.delete(found);
  }
  open.add(store);
  return store;
}

/** Closes every open store and waits until none is still writing the browser's copy. */
export async function closeOpenStores(): Promise<void> {
  const stores = [...open];
  open.clear();
  for (const store of stores) store.close();
  await Promise.all(stores.map((store) => store.flushed()));
}
