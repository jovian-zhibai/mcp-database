# Changelog

## Unreleased

### Fixed
- `is_read_only_query` can no longer be bypassed by `WITH ... DELETE/UPDATE/INSERT`,
  stacked statements (`SELECT 1; DROP TABLE t`), `EXPLAIN <write>`, or pragmas that
  toggle write access (`PRAGMA writable_schema`, `journal_mode`, `query_only`).
  The check now strips string literals/quoted identifiers, rejects multi-statement
  input, and scans the whole statement for write keywords instead of only looking at
  the leading keyword. Read-only sessions (`mode=ro`, `SET SESSION TRANSACTION READ
  ONLY`, `set_session(readonly=True)`) remain the actual boundary — the text guard is
  defence in depth.

### Added
- `tests/test_read_only_guard.py`: 30 guard cases plus adapter-level tests proving a
  read-only SQLite session refuses a CTE-wrapped `DELETE`.

## 0.3.0 (2026-12-02)

### Added
- Pydantic input schemas: every tool validates arguments before touching the database
- Tool annotations (`readOnlyHint`) so MCP clients can tell read-only tools apart
- Structured error responses (`{code, message, hint}`) instead of bare strings

### Fixed
- MongoDB URL scheme detection and config parsing edge cases
- Type annotations cleaned up — `mypy` reports 0 errors
- Lint clean under `ruff` (no behaviour change)

### Changed
- Error payload shape changed from plain string to structured object (breaking for callers that pattern-matched strings)
- CI now runs Python 3.13 and notifies Feishu on failure

## 0.2.0 (2026-06-22)

### Added
- Multi-database connection support via JSON config (`MCP_DATABASE_CONFIG`)
- `schema_diff` tool for cross-database schema comparison
- `check_health` tool for database diagnostics (latency, table count, row counts, largest tables)
- `generate_er_diagram` tool with Mermaid erDiagram output
- `explain_query` tool for query plan analysis (EXPLAIN QUERY PLAN / FORMAT=JSON)
- Query timeout protection (`MCP_QUERY_TIMEOUT`, default 30s)
- Data masking for sensitive columns (`MCP_MASK_SENSITIVE`)
- Competitive comparison table in README
- CONTRIBUTING.md and .editorconfig
- GitHub Actions CI with Python 3.10/3.11/3.12 matrix
- PyPI auto-publish workflow on tag push

### Fixed
- CI pipeline reliability (removed anyio marker conflicts, added test timeout)
- Git history unified to single author (jovian-zhibai)
- README references unified to jovian-zhibai
- JSON config error handling (missing url field, bad syntax)
- Environment variable type conversion errors

## 0.1.0 (2026-05-28)

### Added
- Initial release
- SQLite, PostgreSQL, MySQL adapter support
- 8 MCP tools: list_databases, list_tables, get_table_info, get_schema, query, execute, sample_rows, search_tables
- Read-only by default with write opt-in
- Environment variable configuration (MCP_DATABASE_URL, MCP_DATABASE_TYPE, MCP_DATABASE_READ_ONLY, MCP_MAX_ROWS)
