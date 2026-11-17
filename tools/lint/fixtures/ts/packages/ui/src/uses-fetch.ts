// SPDX-License-Identifier: AGPL-3.0-or-later
// Negative fixture: packages/ui knows a DataLab package and calls the network (rules 1 and 3).
export { chartSpec } from "@datalab/charts";
export const load = (): Promise<Response> => fetch("/api/v1/workspaces");
