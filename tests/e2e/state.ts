// SPDX-License-Identifier: AGPL-3.0-or-later
// What tests/e2e/stack.py and the installation story (US-011) leave for the tests, under target/e2e.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

const FOLDER = resolve(import.meta.dirname, "../../target/e2e");

export interface StackState {
  origin: string;
  setupCode: string;
}

export interface Account {
  email: string;
  password: string;
}

export function stackState(): StackState {
  const file = resolve(FOLDER, "stack.json");
  if (!existsSync(file)) {
    throw new Error("No end-to-end stack: run `just test-e2e`, which installs it first.");
  }
  return JSON.parse(readFileSync(file, "utf-8")) as StackState;
}

const ADMIN = resolve(FOLDER, "admin.json");

export function savedAdministrator(): Account | null {
  return existsSync(ADMIN) ? (JSON.parse(readFileSync(ADMIN, "utf-8")) as Account) : null;
}

export function saveAdministrator(account: Account): void {
  writeFileSync(ADMIN, JSON.stringify(account), { mode: 0o600 });
}
