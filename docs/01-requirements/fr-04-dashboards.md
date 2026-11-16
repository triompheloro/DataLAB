# Dashboards — `FR-DASH`

## Authoring

| ID | Requirement | Release |
|---|---|---|
| FR-DASH-001 | A dashboard is built on one data model, or directly on one dataset. | R1 |
| FR-DASH-002 | A dashboard has one or more pages, each with a canvas of fixed aspect ratio or responsive grid layout, chosen by the author. | R1 |
| FR-DASH-003 | The author adds a visual by choosing a type and dragging fields from the field list into the visual's roles (axis, values, legend, tooltip, small multiples). | R1 |
| FR-DASH-004 | Dragging a field onto the empty canvas creates a visual of a type chosen from the field's type; the author can change the type at any time, keeping field assignments where roles match. | R1 |
| FR-DASH-005 | Visuals can be moved, resized, aligned, distributed, layered, grouped, duplicated and copied between pages, with snapping guides. | R1 |
| FR-DASH-006 | A field used as a value has an aggregation (default from the model) that the author can change; measures are used as defined. | R1 |
| FR-DASH-007 | The author can create a measure or calculated column from the dashboard editor; it is saved in the data model. | R1 |
| FR-DASH-008 | Pages can include text blocks with rich formatting, images, shapes and buttons. | R1 |
| FR-DASH-009 | A dashboard has a theme (colours, fonts, default visual styles) chosen from built-in themes or defined by the author; workspace administrators can set a default theme. | R1 |
| FR-DASH-010 | Built-in colour palettes are distinguishable by people with common colour-vision deficiencies. | R1 |
| FR-DASH-011 | The author can define a separate layout for narrow screens. | R1 |
| FR-DASH-012 | While editing, visuals show real data and update on every change. | R1 |

## Visual types

| ID | Requirement | Release |
|---|---|---|
| FR-DASH-020 | Visual types: bar and column (clustered, stacked, 100% stacked), line, area, combined bar and line, pie and donut, scatter and bubble, histogram, box plot, heat map, treemap, funnel, waterfall, gauge, single value card with comparison, table, pivot table (matrix). | R1 |
| FR-DASH-021 | Every chart type supports: title, axis titles and scales (linear, logarithmic), data labels, legend, sorting, top-N, reference lines, number formats, small multiples. | R1 |
| FR-DASH-022 | Tables and pivot tables support conditional formatting, in-cell bars, totals, column resizing and paging over all rows. | R1 |
| FR-DASH-023 | Each visual has a tooltip showing the values under the pointer, with fields added by the author. | R1 |
| FR-DASH-024 | Each visual has a text alternative and can be shown as a data table, for accessibility. | R1 |
| FR-DASH-025 | Map visuals: filled regions and points on a map, with map tiles served from the deployment (no external request). | R2 |
| FR-DASH-026 | Trend line and forecast on line charts. | R2 |
| FR-DASH-027 | Custom visuals added as plug-ins with a documented, sandboxed interface. | R2 |
| FR-DASH-028 | A visual can display the output of a notebook cell (chart or table). | R1 |

## Interaction

| ID | Requirement | Release |
|---|---|---|
| FR-DASH-040 | Filter controls: list, drop-down, search, range slider, date range with relative periods (last 7 days, this quarter), single or multiple selection. | R1 |
| FR-DASH-041 | Filters apply at three scopes: one visual, one page, the whole dashboard. | R1 |
| FR-DASH-042 | Cross-filtering: selecting marks in a visual filters or highlights the other visuals on the page. The author can configure or disable it per pair of visuals. | R1 |
| FR-DASH-043 | Drill-down and drill-up along a hierarchy inside a visual. | R1 |
| FR-DASH-044 | Drill-through: from a mark, open another page filtered to that mark. | R1 |
| FR-DASH-045 | A viewer can see the rows behind a mark, limited by row-level security and the export permission. | R1 |
| FR-DASH-046 | A viewer can save their own filter state as a personal view and return to the author's default. | R1 |
| FR-DASH-047 | Dashboard parameters: a value chosen by the viewer that measures can use (what-if). | R1 |
| FR-DASH-048 | The filter state is encoded in the page link so that a filtered view can be shared. | R1 |
| FR-DASH-049 | Buttons and marks can navigate to a page, a personal view or an external URL. | R1 |

## Publishing, sharing and export

| ID | Requirement | Release |
|---|---|---|
| FR-DASH-060 | An author publishes a dashboard to make the current draft visible to viewers (`FR-VER-003`). | R1 |
| FR-DASH-061 | A dashboard is shared with users and groups with view or edit permission (`FR-WS-030`). | R1 |
| FR-DASH-062 | Data shown to each viewer is restricted by row-level security evaluated for that viewer. | R1 |
| FR-DASH-063 | A viewer can export a visual's data to CSV and Excel, and a page or the dashboard to PDF and PNG, subject to the export permission. | R1 |
| FR-DASH-064 | Each visual shows when its data was last refreshed. | R1 |
| FR-DASH-065 | A dashboard can refresh its display automatically at an interval set by the author. | R1 |
| FR-DASH-066 | A full-screen presentation mode shows pages without editing controls. | R1 |
| FR-DASH-067 | Scheduled delivery of a dashboard by email as PDF, and alerts when a value crosses a threshold. | R2 |
| FR-DASH-068 | Embedding a dashboard in another web application with signed access, and public links. | R2 |
| FR-DASH-069 | Usage statistics per dashboard (views, viewers, last viewed) are available to its editors. | R1 |
