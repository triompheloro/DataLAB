# Expression language

The one language of sheet formulas, calculated columns, measures, filters and row-level security
rules (`FR-EXPR-001`). Implemented in the Rust crate `dl-expr`
([ADR-0008](../02-architecture/adr/0008-expression-language.md)). This page is the specification;
the function table at the end is generated from the crate's function definitions once they exist,
and until then is the list to implement.

Where Excel has an equivalent, DataLab uses Excel's name, argument order and result
(`FR-EXPR-002`). Differences are listed under [Differences from Excel](#differences-from-excel).

## Where expressions are used

| Context | Evaluated | A bare column reference means | Result |
|---|---|---|---|
| **Cell** — a sheet cell | In the browser or server by the scalar evaluator; parts that refer to datasets are sent as queries | Not applicable (cells use `A1` references) | A value, an array that spills, or an error value |
| **Row** — calculated column, recipe "new column", filter, row-level security rule, quality rule | By the analytical engine, once per row | The value in the current row | One value per row |
| **Aggregate** — measure, visual value | By the analytical engine, once per group of the query | Not allowed outside an aggregation function | One value per group |

In a sheet formula, an aggregate over a dataset — `=SUM(Sales[Amount])` or `=[Total revenue]` with
filter arguments — is an aggregate-context expression evaluated by the engine; its result enters
the cell as a value (`FR-SHEET-022`).

## Lexical rules

| Element | Rule |
|---|---|
| Leading `=` | Required in sheet cells, optional and ignored elsewhere |
| Case | Function names, `TRUE`/`FALSE`, cell references and names are case-insensitive. Stored form: functions in upper case |
| Numbers | `12`, `3.5`, `1e6`, `50%` (= 0.5). The decimal separator is always `.` in the stored form; the editor accepts and displays the user's regional separators |
| Text | `"double quotes"`, a quote inside is doubled: `"say ""hi"""` |
| Argument separator | `,` in the stored form (`;` accepted by the editor in regions that use the decimal comma) |
| Comments | `/* … */` and `// …` to end of line; kept in the stored text |
| White space and line breaks | Free between tokens |
| Array constants | `{1,2,3;4,5,6}` — commas separate columns, semicolons rows (sheets only) |

## Grammar

```ebnf
formula      = [ "=" ] expression ;
expression   = comparison ;
comparison   = concat { ( "=" | "<>" | "<" | "<=" | ">" | ">=" ) concat } ;
concat       = additive { "&" additive } ;
additive     = term { ( "+" | "-" ) term } ;
term         = power { ( "*" | "/" ) power } ;
power        = unary { "^" unary } ;
unary        = ( "-" | "+" ) unary | postfix ;
postfix      = primary { "%" } ;
primary      = number | text | boolean | array
             | function_call
             | column_ref | name_ref | cell_ref
             | "(" expression ")" ;

function_call = identifier "(" [ argument { "," argument } ] ")" ;
argument      = expression | (* empty: omitted optional argument *) ;

column_ref   = [ dataset_name ] "[" field_name "]" ;
dataset_name = identifier | "'" { any character, "'" doubled } "'" ;
field_name   = { any character except "]", "]" doubled } ;

cell_ref     = [ tab_name "!" ] ( cell | cell ":" cell | column ":" column | row ":" row ) [ "#" ] ;
cell         = [ "$" ] column [ "$" ] row ;
tab_name     = identifier | "'" { any character, "'" doubled } "'" ;
name_ref     = identifier ;                        (* named range, table name, recipe parameter *)
table_ref    = identifier "[" [ "#" keyword "," ] ( "@" )? field_name "]" ;   (* sheet tables *)

array        = "{" row_values { ";" row_values } "}" ;
row_values   = constant { "," constant } ;
```

Precedence, highest first: `%` · unary `-` · `^` (left to right, as in Excel) · `*` `/` · `+` `-` ·
`&` · comparisons.

## References

| Form | Meaning | Contexts |
|---|---|---|
| `[Amount]` | Column of the dataset that owns the expression; or a measure of the model. If both exist the expression is rejected as ambiguous and must be qualified | Row, aggregate |
| `Sales[Amount]`, `'Order lines'[Unit price]` | Column of a named dataset of the model or workspace | Row (through `RELATED`), aggregate, cell |
| `[Total revenue]` | A measure | Aggregate, cell |
| `A1`, `$A$1`, `A1:B10`, `A:A`, `3:3`, `Summary!B2`, `'Q3 data'!A1:C9` | Cells and ranges | Cell |
| `A1#` | The whole spilled range that starts at A1 | Cell |
| `Orders[Amount]`, `Orders[@Amount]`, `Orders[#Totals]` | Sheet table references (`FR-SHEET-043`) | Cell |
| `TaxRate` | Named range, or a recipe parameter (`FR-PREP-028`) | Cell, row |

Stored expressions keep stable ids for datasets, columns and measures beside the text, so a rename
rewrites the text everywhere (`FR-MODEL-019`).

## Types

| Type | Notes |
|---|---|
| `number` | 64-bit floating point. Results are displayed rounded to 15 significant digits |
| `integer` | 64-bit; produced by integer columns and counting functions; mixes freely with `number` |
| `decimal` | Fixed-point (38 digits) for columns declared decimal or currency; arithmetic with `number` gives `number` |
| `text` | Unicode |
| `boolean` | `TRUE`, `FALSE` |
| `date`, `datetime`, `time` | First-class types, not serial numbers (see differences). `datetime` is an instant stored in UTC and shown in the document's time zone |
| `duration` | Result of subtracting two date-times; a number of days when used as a number |
| `empty` | The absence of a value: an empty cell, a null in a dataset |
| `error` | Sheets only: `#DIV/0!`, `#VALUE!`, `#REF!`, `#NAME?`, `#N/A`, `#NUM!`, `#SPILL!`, `#CALC!`, `#CIRC!`, `#ACCESS!` (no permission on the data) |
| `array` / `range` | Sheets only: a rectangle of values |

**Conversions.** Operators convert as Excel does: text that looks like a number becomes a number
in arithmetic; a number becomes text with `&`; `TRUE` is 1 in arithmetic. Empty is 0 in arithmetic,
`""` with `&`, and `FALSE` in logic. A conversion that fails is `#VALUE!` in a cell and empty with
a warning in a dataset (see errors below).

**Comparisons.** Text comparison with `=`, `<>`, `<`… is case-insensitive, as in Excel; `EXACT` is
case-sensitive. Values of different types order as: numbers < text < booleans.

**Type checking.** Dataset expressions are fully typed before execution against the model's
schema: unknown columns, wrong argument counts and impossible conversions are reported with their
position (`FR-EXPR-009`). Sheet formulas are checked for syntax and names; value types are dynamic.

## Errors in datasets

Datasets have no error values. In row and aggregate contexts an operation that would be an error
in a sheet (division by zero, failed conversion, lookup miss) yields **empty**, and the query
result carries a warning with the number of rows affected. `IFERROR` and `IFNA` work in both
contexts, so the same expression behaves consistently. `DIVIDE(a, b, [otherwise])` is the
recommended division for measures.

## Decided behaviours (datasets)

Decisions of the M1 sheet-writing work package, from the questions raised by spike S3
([S3 report](../02-architecture/spikes/S3.md)). They apply in datasets (row and aggregate
contexts), where there are no error values; sheet cells keep Excel's behaviour and the
differences are listed in [Differences from Excel](#differences-from-excel). A test cites each.

| Topic | Rule |
|---|---|
| `SUM`, `AVERAGE`, `MIN`, `MAX` over no row | Empty. `COUNT`, `COUNTA`, `DISTINCTCOUNT` over no row are 0. Arithmetic treats empty as 0, so `[Revenue] - [Cost]` over no row is 0 (S3 G2, #198) |
| Comparison with empty | Empty equals only empty (`[Discount] = 0` is false for an empty value, `[Note] = ""` is true). Ordered comparisons (`<`, `<=`, `>`, `>=`) with an empty operand are false. `<>` is the negation of `=`, so `[Status] <> "Paid"` is true for an empty status. The one exception is a row-level security rule reading a user attribute the user lacks, which grants nothing (see the last row) (S3 G3, #199) |
| `IF` without an else branch | Empty, in datasets; `FALSE` in a sheet cell, as Excel (S3 G4, #200) |
| `IFERROR`, `IFNA` | Replace only an error or a failed operation, never an empty value that is in the data (#200) |
| Result type of `IF`, `IFS`, `SWITCH`, `IFERROR` | In datasets, the branches must have one type, or types that widen without loss (`integer` to `number` to `decimal`-with-`number`: `number`; `date` to `datetime`). Mixing text with a number, a date or a boolean is a type error that names the function and the branch (`FR-EXPR-009`); the author converts explicitly with `TEXT` or `VALUE`. Empty is allowed in any branch (S3 G18, #214) |
| `FIND` and `CONTAINS` | Case-sensitive. `SEARCH` and the comparison operators are case-insensitive, as in Excel. The filter operators `contains`, `starts_with`, `ends_with` of [data-queries.md](data-queries.md) are case-insensitive unless `case_sensitive` is true (S3 G8, #204) |
| `DISTINCTCOUNT` | Does not count empty values (S3 G9, #205) |
| `DATEDIF` in months or years | Complete units, counted as Excel does: from 31 January to 28 February is 0 months; the end day must reach the start day of the month (S3 G12, #208) |
| `ROUND`, `ROUNDUP`, `ROUNDDOWN` | Applied to the decimal representation of the value, as Excel: the value is first limited to 15 significant digits, then rounded half away from zero. `ROUND(1.005, 2)` is 1.01 (S3 G13, #209) |
| Row-level security rule reading a user attribute the user lacks | The rule grants no row (deny by default), whatever the comparison. Stated also in [authorization.md](../04-security/authorization.md) (S3 G15, #211) |

Questions about measures, filter modification, periods and relationships (S3 G1, G5 to G7, G10,
G11, G14, G16, G17, G19, G20; issues #197, #201 to #203, #206, #207, #210, #212, #213, #215,
#217) concern milestone M3 and are decided when its sheets are written.

### Checker decisions (WP-M2-05, #271)

- Error spans count characters (code points); the editor converts to UTF-16. Diagnostics are a stable code plus parameters, translated by the consumer.
- Limits: 100,000 characters, 64 nesting levels, `CALCULATE` nested at most 8 deep.
- Column and dataset names are matched with their exact case; function names and `TRUE`/`FALSE` are case-insensitive.
- In datasets `NA()` is empty; `USERGROUPS()` is text; `VLOOKUP` and `XLOOKUP` take the type of the returned column; `DATEADD` and `DATETRUNC` give a date, or a datetime for a datetime argument.
- One dataset per aggregation argument; another dataset's column only through `RELATED` or a lookup.
- A datasets-only function in a sheet cell is refused unless the formula reads a dataset. Cross-dataset aggregations, `COUNTROWS(Sales)` in cells and scalar `MAX(a, b)` in a calculated column stay provisional on S3 G11 and G17 (M3).

### Row-context function decisions (WP-M2-06, #275)

- Empty is 0 in arithmetic and in the numeric arguments of the math functions, as in Excel (`SQRT(empty)` is 0, `LN(empty)` is a domain failure). Conversion functions keep empty as empty. In logic empty is false. Equality: empty equals only empty (the empty text equals empty for text equality); ordered comparisons with an empty operand are false.
- A failed operation gives empty plus a warning counted once per row and kind: `division_by_zero`, `invalid_conversion`, `domain`, `overflow`, `not_available`, `missing_attribute`. `overflow` also covers integer or decimal results out of range, an infinite or NaN number (also read from data) and text too large for a number. `IFERROR` replaces any failure and never a data empty; `IFNA` replaces only `not_available` (`NA()`, `IFS`/`SWITCH` without match). `missing_attribute` is never cleared: a rule that reads an attribute the user lacks grants no row.
- Decimals compute at 38 digits with their own scale; decimal division and decimal `ROUND` with non-literal or more than 30 digits are not compiled yet. `TOINTEGER` fails on a non-whole number; `TOTEXT` of a number uses 15 significant digits; text comparison is case-insensitive then binary; `USERGROUPS()` joins the sorted group names with commas.
- Plan limits: 20,000 nodes, 256 operands per call, depth 200, checked while building.

## Filter modification and periods

Measures can change the filters under which an aggregation is evaluated (`FR-EXPR-005`). The
design follows the well-known pattern of business-intelligence tools, with a smaller surface.

```
CALCULATE(expression, modifier, …)
```

| Modifier | Effect |
|---|---|
| A boolean row expression: `Sales[Region] = "West"` | Adds this filter; **replaces** any filter the query already has on the columns it mentions |
| `KEEPFILTERS(condition)` | Adds the filter without replacing existing ones (intersection) |
| `REMOVEFILTERS(Sales[Region], …)` or `REMOVEFILTERS(Sales)` | Ignores the query's filters and grouping on these columns or on the whole dataset |
| `ALL()` | Ignores every filter and grouping: the grand total |
| `ALLEXCEPT(Sales, Sales[Year])` | Removes all filters on the dataset except on the listed columns |
| `PREVIOUSPERIOD()`, `SAMEPERIODLASTYEAR()`, `PARALLELPERIOD(n, unit)`, `DATESBETWEEN(start, end)` | Shifts or replaces the filter on the model's date table (`FR-MODEL-017`) |
| `YTD()`, `QTD()`, `MTD()` | From the start of the year, quarter or month to the end of the current period |

Examples:

```
Revenue West        = CALCULATE([Total revenue], Sales[Region] = "West")
Share of total      = DIVIDE([Total revenue], CALCULATE([Total revenue], ALL()))
Share within year   = DIVIDE([Total revenue], CALCULATE([Total revenue], ALLEXCEPT(Calendar, Calendar[Year])))
Revenue last year   = CALCULATE([Total revenue], SAMEPERIODLASTYEAR())
Growth              = DIVIDE([Total revenue] - [Revenue last year], [Revenue last year])
Revenue YTD         = CALCULATE([Total revenue], YTD())
```

Rules:

1. Modifiers apply in order: removals first, then additions.
2. **Row-level security is never removable.** `ALL()` and `REMOVEFILTERS` act on the query's
   filters, not on security filters, which are applied beneath every scan
   ([authorization.md](../04-security/authorization.md)).
3. Period modifiers need a date table; without one the measure is rejected with a message that
   offers to create it.
4. `CALCULATE` cannot be nested more than 8 levels; measures referencing measures are expanded
   before compilation and cycles are rejected (`FR-MODEL-012`).
5. There is no implicit row-to-filter conversion: a row expression cannot call a measure. This is
   the main simplification compared with DAX, and it is deliberate.

Window functions over the query's groups — `RUNNINGTOTAL`, `ROLLING`, `RANK`, `SHAREOF` — are
evaluated after grouping, over the visible groups of the query.

## Other languages for a measure or calculated column

A measure or calculated column may instead be written in SQL or Python (`FR-EXPR-007`); its
language is stored with it.

| Language | Calculated column | Measure |
|---|---|---|
| SQL | A scalar expression over the dataset's columns: `amount * (1 - discount)` | An aggregate expression: `SUM(amount) FILTER (WHERE status = 'paid')`. Same function allow-list as user SQL |
| Python | A function body receiving `df` (the dataset as a dataframe, in chunks) and returning a series of the same length | A function body receiving `df` (the rows of one group, referenced columns only) and returning one value |

Both receive the same filter context and security as the Excel-like form, so results agree
wherever they are shown (`FR-EXPR-008`). Python measures run in a sandbox and are slower and
bounded ([query-engine.md](../02-architecture/query-engine.md)); they cannot be used inside
`CALCULATE` of another measure in R1.

## Differences from Excel

| Topic | Excel | DataLab | Why |
|---|---|---|---|
| Dates | Serial numbers | Real date types. Arithmetic still works: `date + 1` is the next day, `date2 - date1` is a number of days. `VALUE(date)` gives Excel's serial number, and `.xlsx` import and export convert | Correct time zones; no 1900 leap-year bug |
| Column references | Not available outside tables | `Dataset[Column]` everywhere | Datasets |
| Volatile functions (`NOW`, `TODAY`, `RAND`) | Recalculated constantly | Fixed until an explicit recalculation, shared by all editors ([collaboration.md](../02-architecture/collaboration.md)); in datasets, fixed per query | Simultaneous editing, caching |
| Implicit intersection (`@`) | Legacy behaviour | Dynamic arrays only | Simplicity |
| Errors in datasets | Not applicable | Empty plus a warning | Engines have no error values |
| Comparison with empty in datasets | A blank cell is 0 or `""` in comparisons (`=A1=0` is TRUE) | Empty equals only empty; ordered comparisons with empty are false ([Decided behaviours](#decided-behaviours-datasets)) | Datasets distinguish empty from zero |
| `SUM`, `AVERAGE`, `MIN`, `MAX` over no row in datasets | `SUM` of nothing is 0 | Empty; counts are 0 | An empty group has no total; arithmetic still treats empty as 0 |
| Mixed-type branches of `IF` in datasets | Dynamic | A type error, because dataset expressions are typed before execution | Columns have one type |
| Regional function names | Translated | English stored form; display translation in R2 (`FR-EXPR-011`) | One stored form |
| Macros, external links, `INDIRECT` across files | Supported | Not supported | Security, reproducibility |

## Function library (R1)

Availability: **A** = all contexts · **S** = sheets (cell context) only · **D** = datasets (row or
aggregate context) only. Optional arguments are in brackets. Each function is implemented once
with a type signature, an SQL translation where availability includes datasets, a scalar
implementation where it includes sheets, documentation in English and French, and rows in the
shared test table.

### Logical

| Function | | Function | |
|---|---|---|---|
| `IF(condition, then, [else])` | A | `IFS(condition1, value1, …)` | A |
| `AND(a, …)` | A | `OR(a, …)` | A |
| `NOT(a)` | A | `XOR(a, …)` | A |
| `SWITCH(value, case1, result1, …, [default])` | A | `IFERROR(value, otherwise)` | A |
| `IFNA(value, otherwise)` | A | `COALESCE(a, …)` | A |
| `TRUE()` | A | `FALSE()` | A |

### Information

| Function | | Function | |
|---|---|---|---|
| `ISBLANK(value)` | A | `ISNUMBER(value)` | A |
| `ISTEXT(value)` | A | `ISLOGICAL(value)` | A |
| `ISDATE(value)` | A | `ISERROR(value)` | A |
| `ISERR(value)` | S | `ISNA(value)` | A |
| `ISEVEN(number)` | A | `ISODD(number)` | A |
| `NA()` | A | `TYPE(value)` | A |

### Math

| Function | | Function | |
|---|---|---|---|
| `ABS(n)` | A | `SIGN(n)` | A |
| `SQRT(n)` | A | `POWER(n, p)` | A |
| `EXP(n)` | A | `LN(n)` | A |
| `LOG(n, [base])` | A | `LOG10(n)` | A |
| `MOD(n, d)` | A | `QUOTIENT(n, d)` | A |
| `DIVIDE(n, d, [otherwise])` | A | `INT(n)` | A |
| `TRUNC(n, [digits])` | A | `ROUND(n, digits)` | A |
| `ROUNDUP(n, digits)` | A | `ROUNDDOWN(n, digits)` | A |
| `MROUND(n, multiple)` | A | `CEILING(n, [significance])` | A |
| `FLOOR(n, [significance])` | A | `EVEN(n)` | A |
| `ODD(n)` | A | `PI()` | A |
| `SIN(x)` | A | `COS(x)` | A |
| `TAN(x)` | A | `ASIN(x)` | A |
| `ACOS(x)` | A | `ATAN(x)` | A |
| `ATAN2(x, y)` | A | `DEGREES(x)` | A |
| `RADIANS(x)` | A | `GCD(a, …)` | A |
| `LCM(a, …)` | A | `FACT(n)` | A |
| `RAND()` | S | `RANDBETWEEN(low, high)` | S |
| `SUMPRODUCT(range1, …)` | S | `CLAMP(n, low, high)` | A |

### Aggregation

On a range in a sheet; on a column or row expression over the current group in a dataset.

| Function | | Function | |
|---|---|---|---|
| `SUM(x, …)` | A | `AVERAGE(x, …)` | A |
| `MIN(x, …)` | A | `MAX(x, …)` | A |
| `COUNT(x, …)` | A | `COUNTA(x, …)` | A |
| `COUNTBLANK(x)` | A | `COUNTROWS([dataset])` | D |
| `DISTINCTCOUNT(x)` | A | `MEDIAN(x, …)` | A |
| `MODE(x, …)` | A | `PRODUCT(x, …)` | A |
| `STDEV(x, …)` | A | `STDEVP(x, …)` | A |
| `VAR(x, …)` | A | `VARP(x, …)` | A |
| `PERCENTILE(x, k)` | A | `QUARTILE(x, quart)` | A |
| `GEOMEAN(x, …)` | A | `CORREL(x, y)` | A |
| `FIRST(x, [order_by])` | D | `LAST(x, [order_by])` | D |
| `TEXTJOIN(delimiter, ignore_empty, x, …)` | A | `WEIGHTEDAVERAGE(x, weights)` | A |

### Conditional aggregation

| Function | | Function | |
|---|---|---|---|
| `SUMIF(range, criterion, [sum_range])` | A | `SUMIFS(sum_range, range1, criterion1, …)` | A |
| `COUNTIF(range, criterion)` | A | `COUNTIFS(range1, criterion1, …)` | A |
| `AVERAGEIF(range, criterion, [average_range])` | A | `AVERAGEIFS(average_range, range1, criterion1, …)` | A |
| `MINIFS(min_range, range1, criterion1, …)` | A | `MAXIFS(max_range, range1, criterion1, …)` | A |

Criteria follow Excel: a value, or text with an operator (`">100"`, `"<>West"`) and wildcards
(`*`, `?`). In datasets, ranges are columns.

### Text

| Function | | Function | |
|---|---|---|---|
| `LEN(text)` | A | `LEFT(text, [n])` | A |
| `RIGHT(text, [n])` | A | `MID(text, start, n)` | A |
| `UPPER(text)` | A | `LOWER(text)` | A |
| `PROPER(text)` | A | `TRIM(text)` | A |
| `CLEAN(text)` | A | `CONCAT(a, …)` | A |
| `CONCATENATE(a, …)` | A | `SUBSTITUTE(text, old, new, [instance])` | A |
| `REPLACE(text, start, n, new)` | A | `FIND(needle, text, [start])` | A |
| `SEARCH(needle, text, [start])` | A | `EXACT(a, b)` | A |
| `REPT(text, n)` | A | `TEXT(value, format)` | A |
| `VALUE(text)` | A | `NUMBERVALUE(text, [decimal], [group])` | A |
| `FIXED(n, [decimals], [no_commas])` | A | `CHAR(code)` | A |
| `CODE(text)` | A | `UNICHAR(code)` | A |
| `UNICODE(text)` | A | `T(value)` | A |
| `TEXTBEFORE(text, delimiter, [instance])` | A | `TEXTAFTER(text, delimiter, [instance])` | A |
| `TEXTSPLIT(text, column_delimiter, [row_delimiter])` | S | `SPLITPART(text, delimiter, index)` | A |
| `REGEXTEST(text, pattern)` | A | `REGEXEXTRACT(text, pattern, [group])` | A |
| `REGEXREPLACE(text, pattern, replacement)` | A | `PADLEFT(text, length, [with])` | A |
| `PADRIGHT(text, length, [with])` | A | `CONTAINS(text, needle)` | A |

Regular expressions use the RE2 syntax (no backtracking), identical in both back ends.

### Date and time

| Function | | Function | |
|---|---|---|---|
| `TODAY()` | A | `NOW()` | A |
| `DATE(year, month, day)` | A | `TIME(hour, minute, second)` | A |
| `DATEVALUE(text, [format])` | A | `TIMEVALUE(text)` | A |
| `YEAR(d)` | A | `MONTH(d)` | A |
| `DAY(d)` | A | `HOUR(t)` | A |
| `MINUTE(t)` | A | `SECOND(t)` | A |
| `QUARTER(d)` | A | `WEEKDAY(d, [type])` | A |
| `WEEKNUM(d, [type])` | A | `ISOWEEKNUM(d)` | A |
| `EOMONTH(d, months)` | A | `EDATE(d, months)` | A |
| `DATEDIF(start, end, unit)` | A | `DAYS(end, start)` | A |
| `NETWORKDAYS(start, end, [holidays])` | A | `WORKDAY(start, days, [holidays])` | A |
| `YEARFRAC(start, end, [basis])` | A | `DATEADD(d, n, unit)` | A |
| `DATETRUNC(d, unit)` | A | `CONVERTTZ(datetime, from_zone, to_zone)` | A |
| `MONTHNAME(d, [short])` | A | `DAYNAME(d, [short])` | A |

### Lookup and reference

| Function | | Function | |
|---|---|---|---|
| `XLOOKUP(value, lookup, return, [if_not_found], [match_mode], [search_mode])` | A | `VLOOKUP(value, table, column_index, [approximate])` | A |
| `HLOOKUP(value, table, row_index, [approximate])` | S | `INDEX(range, row, [column])` | S |
| `MATCH(value, range, [match_type])` | S | `XMATCH(value, range, [match_mode], [search_mode])` | S |
| `CHOOSE(index, value1, …)` | A | `RELATED(Dataset[Column])` | D |
| `OFFSET(reference, rows, columns, [height], [width])` | S | `INDIRECT(text)` | S |
| `ROW([reference])` | S | `COLUMN([reference])` | S |
| `ROWS(range)` | S | `COLUMNS(range)` | S |

In datasets, `XLOOKUP` and `VLOOKUP` take columns of another dataset as lookup and return
arguments — `XLOOKUP([CustomerId], Customers[Id], Customers[Name])` — and compile to a join; the
lookup column must be unique or the first match in the dataset's stored order is used, with a
warning. `RELATED` follows a model relationship from the "many" side to the "one" side.

### Dynamic arrays

| Function | | Function | |
|---|---|---|---|
| `FILTER(array, include, [if_empty])` | S | `SORT(array, [index], [order], [by_column])` | S |
| `SORTBY(array, by1, [order1], …)` | S | `UNIQUE(array, [by_column], [exactly_once])` | S |
| `SEQUENCE(rows, [columns], [start], [step])` | S | `TRANSPOSE(array)` | S |
| `TAKE(array, rows, [columns])` | S | `DROP(array, rows, [columns])` | S |
| `VSTACK(array1, …)` | S | `HSTACK(array1, …)` | S |

`FILTER`, `SORT`, `UNIQUE` and `TAKE` accept a dataset or its columns as `array`; they are then
executed by the engine and at most 10,000 rows spill into the sheet (`FR-SHEET-022`).

### Filter modification and windows

| Function | | Function | |
|---|---|---|---|
| `CALCULATE(expression, modifier, …)` | D | `ALL()` | D |
| `REMOVEFILTERS(column_or_dataset, …)` | D | `KEEPFILTERS(condition)` | D |
| `ALLEXCEPT(dataset, column, …)` | D | `DATESBETWEEN(start, end)` | D |
| `PREVIOUSPERIOD([n])` | D | `SAMEPERIODLASTYEAR()` | D |
| `PARALLELPERIOD(n, unit)` | D | `YTD([year_end])` | D |
| `QTD()` | D | `MTD()` | D |
| `RUNNINGTOTAL(measure, [order_by])` | D | `ROLLING(measure, n, unit, [aggregation])` | D |
| `RANK(measure, [order], [ties])` | D | `SHAREOF(measure, [level])` | D |

### Conversion

| Function | | Function | |
|---|---|---|---|
| `TONUMBER(value)` | A | `TOINTEGER(value)` | A |
| `TOTEXT(value)` | A | `TODATE(value, [format])` | A |
| `TODATETIME(value, [format], [zone])` | A | `TOBOOLEAN(value)` | A |

### Current user

| Function | | Function | |
|---|---|---|---|
| `USEREMAIL()` | D | `USERGROUPS()` | D |
| `USERATTRIBUTE(name)` | D | `USERINGROUP(group)` | D |

Evaluated from the security context of whoever runs the query; meant for row-level security rules
(`FR-WS-041`). A measure or column that uses them makes results depend on the viewer.

### Financial

| Function | | Function | |
|---|---|---|---|
| `PMT(rate, periods, present, [future], [type])` | S | `PV(rate, periods, payment, [future], [type])` | S |
| `FV(rate, periods, payment, [present], [type])` | S | `NPV(rate, value1, …)` | S |
| `IRR(values, [guess])` | S | `RATE(periods, payment, present, [future], [type], [guess])` | S |

## Conformance

- **Shared test table:** for every function, rows of `(arguments, expected result)` run through
  both back ends; for functions with an Excel equivalent the expected results are Excel's.
- **Reference suite of spike S3:** 200 measures with filter modification, compared with
  hand-computed results.
- **Parser:** round trip `text → tree → text` preserves the text, including comments and spacing;
  fuzzing finds no crash and no expression that parses differently in the browser and the server
  (they are the same code).
