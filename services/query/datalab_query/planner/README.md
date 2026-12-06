# The plan and its expressions

A plan (`plan.py`) is the one language between the callers and the executor. This page defines
the expression nodes: what the Rust crate `dl-expr` writes (`datalab_core.compile_expression`)
and `sqlgen/expressions.py` turns into DuckDB expressions. Nothing here is SQL text: a literal is
a value, a column is a name, a call is an operation of the closed list below, and a plan that
names anything else is refused when it is read.

## Nodes

| Node | Fields | Meaning |
|---|---|---|
| `literal` | `value`: a boolean, a whole number, a finite number, a text or null | A constant. A whole number is an `integer`, a number with a point or an exponent a `number`, null the empty value |
| `column` | `name` | A column of the input, by name, whatever the name is |
| `call` | `op`, `type`, `of`, `args` | An operation. `type` is the type of the result, `of` the type of the operands where the meaning depends on it (`"integer"`, or `"number,text"` for two operands of different types, left then right) |
| `compare`, `and`, `or`, `not`, `is_null` | | The first vocabulary of the executor, with SQL semantics (an empty operand gives an empty result). They may be mixed with calls |

Types: `integer` (64 bits), `number` (a 64-bit float), `decimal`, `text`, `boolean`, `date`,
`datetime`, `time`, `duration`, `empty`.

## Meaning

**Empty.** The empty value is null. In arithmetic and in the numeric arguments of the math
functions it is 0, in logic it is false, with `&` it is the empty text. Elsewhere it stays empty.

**Failure.** Datasets have no error values. An operation that would be an error in a sheet gives
the empty value and is *counted*. The failures are of five kinds (`missing_attribute` is the
sixth, of the user functions):

| Kind | When |
|---|---|
| `division_by_zero` | A zero divisor (an empty divisor is zero), `MOD`, `QUOTIENT`, `ATAN2(0, 0)`, `LOG(x, 1)`, `0 ^ negative`, `FLOOR(x, 0)`. `DIVIDE` does not fail: it gives its third argument, or empty |
| `invalid_conversion` | Text that is not a number, a boolean or an ISO date where one is needed; a number that is not whole in `TOINTEGER` |
| `domain` | A text, date or time function given a value outside what it takes (WP-M2-07, below), `SQRT` of a negative number, `LN` and `LOG` of a number that is not above zero, `ASIN` and `ACOS` outside -1 and 1, `0 ^ 0`, a negative number to a power that is not whole, a negative argument of `GCD`, `LCM`, `FACT`, a sign that does not fit in `MROUND`, `CEILING`, `FLOOR`, `CLAMP` with low above high |
| `overflow` | A date before 0001-01-01 or after 9999-12-31, a text of more than 32,767 characters from `REPT`, `PADLEFT`, `PADRIGHT`, a number of 10^15 or more in `TEXT` and `FIXED`, an integer or decimal result out of range, a number that is infinite or not a number (also read from the data), `FACT` above 170, text that is a number too large |
| `not_available` | `NA()`, `IFS` and `SWITCH` with nothing that matches, a needle that is not found (`FIND`, `SEARCH`, `TEXTBEFORE`, `TEXTAFTER`, `REGEXEXTRACT`) |
| `missing_attribute` | `USERATTRIBUTE` of a name the user does not have |

A call whose argument failed is empty and carries the failures of its arguments, so a failure
is counted once per row and per kind whatever the operations above it. `IF`, `IFS`, `SWITCH` and
`COALESCE` read only the branch they take. `IFERROR` replaces any failure by its second argument,
`IFNA` only `not_available`; neither replaces an empty value that is in the data. `ISBLANK`,
`ISNUMBER`, `ISERROR`, `ISNA` and `TYPE` look at a failure without failing.

`sqlgen.relation.build_checked` returns the relation and the checks that count; `Built.warnings()`
gives, per kind, the number of rows where it happened. An expression that is a security rule goes
through `Stager.rule_predicate`: a rule that failed, or that read an attribute the user lacks,
grants no row, whatever the comparison.

## Operations

`a`, `b` are operands. Every number operand reads empty as 0.

| `op` | Result | Semantics |
|---|---|---|
| `add` `sub` `mul` | `integer`, `decimal` or `number` | Exact for integers and decimals (overflow is a failure, never a wrap-around); doubles otherwise |
| `div` | `number` | Division of two numbers; a zero divisor fails. (A division of two decimals is not generated) |
| `pow` | `number` | `a ^ b`, see `domain`, `division_by_zero`, `overflow` |
| `neg` `pos` | the operand's | Sign |
| `eq` `ne` | `boolean` | Empty equals only empty; the empty text equals the empty value; text ignores case; `<>` is the negation of `=`. With `of` of two types the operands are never equal |
| `lt` `le` `gt` `ge` | `boolean` | False when an operand is empty; text ignores case. With `of` of two types: numbers < text < booleans |
| `concat` | `text` | `&`: empty is the empty text; a number is written with at most 15 digits |
| `convert` | `type` | From `of`: number from text (a sign, digits with a point, an exponent; no separators), from boolean (1 or 0), from a date (Excel's serial number from 1899-12-30); integer from text, number or decimal only when whole; boolean from a number (not 0) or `true`/`false` text; text from a number, boolean or date; date and datetime from ISO text. An empty value stays empty |
| `trunc_int` | `integer` | A number cut toward zero (the digits of `ROUND`) |
| `numbervalue` | `number` | `NUMBERVALUE(text, decimal, group)` |
| `if` | `type` | Three operands; an empty condition is false |
| `ifs` | `type` | Pairs of condition and value, flat; no condition true is `not_available` |
| `and` `or` `xor` `not` | `boolean` | Empty is false; every operand is read |
| `iferror` `ifna` `coalesce` | `type` | See Failure; `coalesce` is the first value that is not empty |
| `na` | `empty` | Empty, with `not_available` |
| `is_blank` `has_value` `is_error` `is_na` `type_code` | `boolean`, `integer` | `ISBLANK`; `ISNUMBER` and its kind (the type is known when the plan is written, `has_value` is that the value is not empty); `ISERROR`; `ISNA`; `TYPE` (1 number, 2 text, 4 boolean, 16 failed) |
| `is_even` `is_odd` | `boolean` | On the whole part |
| `abs` `sign` `sqrt` `exp` `ln` `log` `log10` `int` `sin` `cos` `tan` `asin` `acos` `atan` `atan2` `degrees` `radians` `fact` | | `LOG(n, base)`; `INT` is the floor |
| `mod` | `type` | The sign of the divisor |
| `quotient` | `integer` | Cut toward zero |
| `divide` | `number` | Three operands; the third is `null` when omitted |
| `trunc` `round` `roundup` `rounddown` | the operand's | Two operands (number, digits). A number is first limited to 15 significant digits, then rounded in decimal, half away from zero (`round`), away from zero (`roundup`) or toward zero (`rounddown`, `trunc`): `ROUND(1.005, 2)` is 1.01. A decimal is rounded exactly; the digits of `roundup`, `rounddown` and `trunc` of a decimal must be written in the expression |
| `mround` `ceiling` `floor` `even` `odd` | the operand's | Excel's rules for the signs; the ratio and the product are cut at 15 digits, so `CEILING(0.6, 0.2)` is 0.6 |
| `gcd` `lcm` `clamp` | | `GCD` and `LCM` of whole numbers |
| `user_email` `user_groups` `user_attribute` `user_in_group` | | Read the facts of the security context passed to `build` (`UserFacts`); never anything of the plan. Without it they are refused. `USERGROUPS()` is the sorted names joined by commas |

### Text, date and time operations (WP-M2-07)

Their meaning is in [expression-language.md](../../../../docs/05-api/expression-language.md)
("Text, date and time function decisions"). An empty text operand is the empty text, an empty
number is 0, an empty date or time gives an empty result without a failure. Every optional operand
is written in the plan, with its default. A pattern, a replacement, a group, a format and the
decimals of `fixed` are literals of the plan, and the generator reads them again as strictly as
the compiler wrote them: a plan that gives anything else is refused before the query is built.

| `op` | Operands | Result |
|---|---|---|
| `len` `upper` `lower` `proper` `trim` `clean` | text | integer or text |
| `left` `right` | text, count | text; a negative count is `domain` |
| `mid` | text, start, count | text; a start before 1 or a negative count is `domain` |
| `concat_all` | text, ... | text |
| `substitute` | text, old, new, instance (`null` for every occurrence) | text; an instance below 1 is `domain` |
| `replace` | text, start, count, new | text |
| `find` `search` | needle, text, start | integer; `search` has the wildcards `?`, `*`, `~` |
| `exact` `contains` | text, text | boolean |
| `rept` | text, count | text |
| `text_number` | number (`of`: `integer`, `number`, `decimal`), the number format | text; the format is the JSON list `[prefix, digits, grouping, decimals, percent, suffix]` |
| `text_date` | date, instant or time (`of`: `date`, `datetime`, `time`), the date format | text; the format is the JSON list of `["t", token]` and `["l", literal]` |
| `fixed` | number (`of`), decimals, no_commas | text; the last two are literals |
| `char` `unichar` | code | text |
| `code` `unicode` | text | integer |
| `t` | any value (`of`) | text |
| `textbefore` `textafter` | text, delimiter, instance | text |
| `splitpart` | text, delimiter, index | text |
| `padleft` `padright` | text, length, with | text |
| `regextest` | text, pattern | boolean |
| `regexextract` | text, pattern, group | text; no match is `not_available` |
| `regexreplace` | text, pattern, replacement | text; every match, `\0` to `\9` and `\\` |
| `today` `now` | none | date, instant: the instant `now` given to the query (`build`, `Stager`) |
| `date` `time` | whole numbers | date, time |
| `parse_date` | text, the reading format | date; text that does not read is `invalid_conversion` |
| `parse_datetime` | text, the reading format or `null` (ISO), zone or `null` (UTC) | instant |
| `year` `month` `day` `quarter` | date | integer |
| `hour` `minute` `second` | time | integer |
| `weekday` `weeknum` | date, type | integer |
| `isoweeknum` | date | integer |
| `eomonth` `edate` | date, months | date |
| `datedif` | start, end, unit | integer |
| `days` `networkdays` `workday` | dates, (days) | integer, integer, date |
| `yearfrac` | start, end, basis | number |
| `dateadd` | date or instant (`of`), count, unit | date or instant |
| `datetrunc` | date or instant (`of`), unit | date or instant |
| `converttz` | instant, from zone, to zone | instant |
| `monthname` `dayname` | date, short | text |

The conversions of `convert` also read text as a time and an instant as a time of day (UTC).
The engine macros of these operations (`dl_left`, `dl_proper`, `dl_search`, `dl_date`,
`dl_local_instant`...) are installed with the others; a character of a text is a code point, so the
cuts go through the list of the characters of the text and not through the engine's `left`.

## Limits

An expression has at most 20,000 nodes, a call at most 256 operands, and its plan is at most 200
deep. The compiler counts both as it builds and refuses (`not_compiled`, `too_large`) as soon as
they are passed, so the work is bounded whatever the text; a chain of more than 199 operators of
one level is refused as `too_deep`. A column named in the plan is quoted as an identifier before the engine reads
it, so `a.b`, `*` and a name with quotes are one column each.

## What is evaluated how

A zone name is checked against `sqlgen/zones.py` (the IANA names the engine knows) before it is
given to the engine, and a pattern is checked once against the engine before the first row is
read, so that neither can fail the query half way. The time zone of the session of the engine is
never used.

The calls of one height are evaluated together as columns of the relation (a stage), and the
calls above read those columns, so an operation that uses an operand twice does not copy its
expression. The engine macros (`sqlgen/macros.py`) are fixed texts, installed in the connection
by `build`.
