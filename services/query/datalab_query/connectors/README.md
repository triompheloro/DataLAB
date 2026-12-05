# Connectors

A connector reads a source for DataLab (`FR-PREP-011`, `NFR-MNT-007`). Adding one touches one
directory of this package and nothing else: the registry finds it.

## Adding a connector

1. Make a directory `datalab_query/connectors/<name>/` with an `__init__.py` that defines
   `CONNECTOR`, an object that follows the `Connector` protocol of `protocol.py`.
2. `registry.discover()` imports every subpackage and registers each `CONNECTOR` under its
   `type_id`. A directory without `CONNECTOR` is passed over (the file connectors read Parquet
   that a parser sandbox wrote, not a source). Two connectors with one `type_id` are an error.
3. The API lists the connectors at `GET /connector-types` with their `config_schema()`; the
   connection endpoints use whichever connector the connection's `connection_type` names.

## The protocol

```
type_id            stable identifier stored with each connection, lower case
display_name       what a person reads
config_schema()    JSON Schema of the connection's settings
capabilities()     Capabilities(dialect, pushdown): SQLGlot's dialect name and what the
                   source can run
test(target)       TestResult(latency_ms, table_count), or ConnectorError
describe(target, schema=None, table=None)
                   the schemas; with `schema`, its tables and views; with `table` too, its
                   columns (name, type, nullable, position)
read(target, table, columns, limit)
                   Arrow record batches, at most `limit` rows and never more than MAX_ROWS
```

The methods block (the drivers do): the API service calls them in a worker thread. A failure is
a `ConnectorError(code, message)`: `code` is one of `unreachable`, `authentication_failed`,
`tls_failed`, `timeout`, `failed`, `unknown_table`; `message` is the driver's own words with the
credentials removed (`scrub`).

## Rules every connector follows

- **The destination is not the connector's to choose.** `Target.endpoint` is what the outgoing
  guard of `datalab_common.egress` allowed: connect to `endpoint.address`, never to the host name
  (no second resolution), and name the server `endpoint.host` in TLS. A connector opens no other
  connection. Prefer a driver that is pure Python and on the licence allow-list.
- **TLS is always on** (version 1.2 or later; the SQL Server connector, through python-tds and pyOpenSSL, speaks 1.2 only) and verifies the server by default (`Settings.tls`). A custom authority
  (`ca_certificate`, PEM) replaces the system's for the connection; `verify=False` is an explicit,
  audited choice. `tls.context()` builds the context; it names the server whatever host the driver
  is given.
- **Credentials** arrive as `SecretValue`s in `Target.credentials`, for the duration of one call.
  They are never logged, returned or kept, and are removed from every error message.
- **Budgets**: `CONNECT_TIMEOUT_SECONDS`, `STATEMENT_TIMEOUT_SECONDS`, `MAX_ROWS` and
  `MAX_LISTED` of `protocol.py` apply to every call; the session is read-only where the source
  allows it.
- **SQL text** holds no value: values are bound parameters, and the one identifier a read quotes
  is the table's own, confirmed by the catalogue first (`NFR-SEC-008`). The SQL lint
  (`tools/lint/sql_strings.py`) applies: a dialect defines its own `quote_identifier`.

`sqlbase.SqlConnector` implements the protocol for a DB-API driver: a SQL connector gives
`open`, `classify` and the five catalogue statements of its dialect.
