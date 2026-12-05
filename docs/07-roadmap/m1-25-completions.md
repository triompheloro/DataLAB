# Specification completions made by WP-M1-25

Every place where the specification was completed to write the sheets of milestone M2, for review
with the sheets. Decisions were taken by the orchestrator under the project owner's delegation;
each is traced to the specification question that asked for it.

| Issue | Decision | Files |
|---|---|---|
| #198 (S3 G2) | `SUM`, `AVERAGE`, `MIN`, `MAX` over no row are empty; counts are 0 | `expression-language.md` "Decided behaviours" |
| #199 (S3 G3) | Empty equals only empty; ordered comparisons with empty are false; `<>` negates `=` | same |
| #200 (S3 G4) | `IF` without else is empty in datasets; `IFERROR` and `IFNA` never replace a data empty | same |
| #204 (S3 G8) | `FIND` and `CONTAINS` are case-sensitive; `SEARCH` and comparisons are not; filter operators `contains`, `starts_with`, `ends_with` are case-insensitive unless asked | same |
| #205 (S3 G9) | `DISTINCTCOUNT` does not count empty | same |
| #208 (S3 G12) | `DATEDIF` counts complete units as Excel | same |
| #209 (S3 G13) | `ROUND` works on the decimal representation as Excel (`ROUND(1.005, 2)` is 1.01) | same |
| #211 (S3 G15) | A rule reading an absent user attribute grants no row | `expression-language.md`, `authorization.md` "Row-level security" |
| #214 (S3 G18) | Branches of `IF`, `IFS`, `SWITCH`, `IFERROR` have one type or widen without loss; text mixed with another type is a type error | `expression-language.md` |
| #221, #222 (S5) | What matches the step type's pattern, and how matching is verified (tree matching, regeneration and canonical comparison, engine parser gate for SQL) | `steps.md` "Generation and matching", ADR-0009 |
| #223 (S5) | Parameter invariants live in a `validate(params)` function of the step type | `steps.md` |
| S1 proposals | The four changes to the query service (memory per thread, narrow reads, one admission unit per dashboard page, a mandatory result cache) | `query-engine.md`, ADR-0004 |
| — | The parameter schemas of the recipe step types deferred by steps.md | new `step-parameters.md`, `steps.md` |
| — | Backlog: WP-M2-09 split into WP-M2-09 and WP-M2-24 (generation and matching), WP-M2-14 split into WP-M2-14 and WP-M2-25 (profiles, pushdown, parameters); traceability updated | `backlog.md`, `traceability.md` |

## Questions carried to later milestones

- Measures, periods and relationships (S3 G1, G5 to G7, G10, G11, G14, G16, G17, G19, G20:
  #197, #201 to #203, #206, #207, #210, #212, #213, #215, #217): decided by WP-M2-23.
- #224 (`ml.train` seed): milestone M6. #134 (large sheet loading): before WP-M4-01.
- S4: #235 to #245 (sandbox and GPU): before WP-M6-09, and #237 before the escape suite runs on
  gVisor.
- M1-24: #248 to #254.

## Needs the owner

Nothing blocks M2. These choices are worth a look, because they set product behaviour:

- Empty values in comparisons (#199): `[Status] <> "Paid"` is true for an empty status.
- `CONTAINS` is case-sensitive while the comparison operators are not (#204).
- `ROUND` follows Excel's decimal behaviour, not the engine's binary one (#209).
