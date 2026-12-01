"""mcp-database — MCP server for multi-database access.

Provides tools for Claude to query, inspect, and manage databases
(SQLite, PostgreSQL, MySQL) through the Model Context Protocol.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import cast

from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from mcp_database.adapters.base import DatabaseAdapter, is_read_only_query, quote_identifier
from mcp_database.connection_manager import ConnectionManager
from mcp_database.er_diagram import generate_er_diagram as _generate_er_diagram
from mcp_database.masking import mask_sensitive_columns
from mcp_database.schema_diff import diff_schemas

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Structured error response
# ---------------------------------------------------------------------------


def _error(msg: str, details: str | None = None) -> str:
    return json.dumps({"error": msg, "details": details} if details else {"error": msg})


# ---------------------------------------------------------------------------
# Input schemas
# ---------------------------------------------------------------------------


class ListTablesInput(BaseModel):
    database: str | None = Field(None, description="Name of the database within the connection")
    connection_name: str = Field("default", description="Name of the database connection")


class GetTableInfoInput(BaseModel):
    table: str = Field(..., min_length=1, description="Table name")
    database: str | None = Field(None, description="Name of the database within the connection")
    connection_name: str = Field("default", description="Name of the database connection")


class GetSchemaInput(BaseModel):
    database: str | None = Field(None, description="Name of the database within the connection")
    connection_name: str = Field("default", description="Name of the database connection")


class QueryInput(BaseModel):
    sql: str = Field(..., min_length=1, description="SQL query to execute")
    database: str | None = Field(None, description="Name of the database within the connection")
    max_rows: int = Field(100, ge=1, le=10000, description="Maximum number of rows to return")
    connection_name: str = Field("default", description="Name of the database connection")


class ExecuteInput(BaseModel):
    sql: str = Field(..., min_length=1, description="SQL statement to execute")
    database: str | None = Field(None, description="Name of the database within the connection")
    connection_name: str = Field("default", description="Name of the database connection")


class SampleRowsInput(BaseModel):
    table: str = Field(..., min_length=1, description="Table name")
    limit: int = Field(5, ge=1, le=20, description="Number of rows to sample")
    database: str | None = Field(None, description="Name of the database within the connection")
    connection_name: str = Field("default", description="Name of the database connection")


class SearchTablesInput(BaseModel):
    keyword: str = Field(..., min_length=1, description="Keyword to search for in table and column names")
    database: str | None = Field(None, description="Name of the database within the connection")
    connection_name: str = Field("default", description="Name of the database connection")


class SchemaDiffInput(BaseModel):
    source_connection: str = Field(..., min_length=1, description="Source connection name")
    target_connection: str = Field(..., min_length=1, description="Target connection name")
    table_name: str = Field("", description="Optional table name to diff")


class CheckHealthInput(BaseModel):
    connection_name: str = Field("default", description="Name of the database connection")


class GenerateERDiagramInput(BaseModel):
    connection_name: str = Field("default", description="Name of the database connection")
    format: str = Field("mermaid", description="Output format (currently only 'mermaid')")


class ExplainQueryInput(BaseModel):
    query: str = Field(..., min_length=1, description="SQL SELECT or WITH...SELECT statement to explain")
    connection_name: str = Field("default", description="Name of the database connection")


class DiagnoseConnectionInput(BaseModel):
    connection_name: str = Field("default", description="Name of the database connection")


# ---------------------------------------------------------------------------
# Lifespan context
# ---------------------------------------------------------------------------


@dataclass
class AppContext:
    connection_manager: ConnectionManager = field(default_factory=ConnectionManager)


@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    """Load connections on startup, disconnect on shutdown."""
    cm = ConnectionManager()
    cm.load_from_env()

    if not cm.has_connections:
        logger.warning("No database connections configured.")

    try:
        yield AppContext(connection_manager=cm)
    finally:
        cm.disconnect_all()


# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "Database Server",
    lifespan=app_lifespan,
)


def _get_adapter(ctx: Context | None, connection_name: str = "default") -> DatabaseAdapter:
    """Get a database adapter by connection name.

    Raises ValueError with user-friendly message if connection is unavailable.
    """
    app_ctx: AppContext = cast(Context, ctx).request_context.lifespan_context
    try:
        return app_ctx.connection_manager.get(connection_name)
    except ValueError:
        raise
    except Exception as e:  # noqa: BLE001 - normalized into a user-facing ValueError
        raise ValueError(f"Database connection error: {e}")


def _get_manager(ctx: Context | None) -> ConnectionManager:
    """Get the ConnectionManager from app context."""
    app_ctx: AppContext = cast(Context, ctx).request_context.lifespan_context
    return app_ctx.connection_manager


# ---------------------------------------------------------------------------
# Shared annotation presets
# ---------------------------------------------------------------------------

_READ_ONLY_TOOL = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

_WRITE_TOOL = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool(annotations=_READ_ONLY_TOOL)
def list_databases(ctx: Context) -> str:
    """List all configured database connections and their status.

    Returns JSON with connection names, types, status, and masked URLs.
    """
    try:
        cm = _get_manager(ctx)
        connections = cm.list_all()
        if not connections:
            return "No databases configured."
        return json.dumps(connections, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.exception("list_databases failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def list_tables(
    database: str | None = None,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """List all tables in a database.

    Args:
        database: Name of the database within the connection (optional).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        ListTablesInput(database=database, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        tables = adapter.list_tables(database)
        if not tables:
            return f"No tables found in {connection_name}."
        return "\n".join(tables)
    except Exception as e:
        logger.exception("list_tables failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def get_table_info(
    table: str,
    database: str | None = None,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Get detailed information about a table: columns, types, row count.

    Args:
        table: Table name.
        database: Name of the database within the connection (optional).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        GetTableInfoInput(table=table, database=database, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        info = adapter.get_table_info(table, database)

        lines = [f"Table: {info.name}", f"Rows: {info.row_count}", "", "Columns:"]
        for col in info.columns:
            parts = [col["name"], col["type"]]
            if col.get("primary_key"):
                parts.append("PK")
            if not col.get("nullable", True):
                parts.append("NOT NULL")
            if col.get("default") is not None:
                parts.append(f"DEFAULT {col['default']}")
            lines.append(f"  {' '.join(parts)}")

        if info.create_sql:
            lines.extend(["", "CREATE SQL:", info.create_sql])

        return "\n".join(lines)
    except Exception as e:
        logger.exception("get_table_info failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def get_schema(
    database: str | None = None,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Get the full database schema (CREATE TABLE statements for all tables).

    Args:
        database: Name of the database within the connection (optional).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        GetSchemaInput(database=database, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        return adapter.get_schema(database)
    except Exception as e:
        logger.exception("get_schema failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def query(
    sql: str,
    database: str | None = None,
    max_rows: int = 100,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Execute a read-only SQL query (SELECT, SHOW, DESCRIBE, EXPLAIN) and return results.

    Args:
        sql: SQL query to execute.
        database: Name of the database within the connection (optional).
        max_rows: Maximum number of rows to return (default: 100).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        QueryInput(sql=sql, database=database, max_rows=max_rows, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        cm = _get_manager(ctx)
        max_rows = min(max_rows, cm.global_max_rows)

        if not is_read_only_query(sql):
            return _error("Only read-only queries are allowed. Use the execute tool for write operations.")

        result = adapter.execute_query(sql, database=database, max_rows=max_rows, timeout=cm.query_timeout)

        if cm.mask_sensitive:
            result.rows = mask_sensitive_columns(result.columns, result.rows)

        return result.to_table(max_rows=max_rows)
    except RuntimeError as e:
        return _error(str(e))
    except Exception as e:
        logger.exception("query failed")
        return _error(str(e))


@mcp.tool(annotations=_WRITE_TOOL)
def execute(
    sql: str,
    database: str | None = None,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Execute a write SQL statement (INSERT, UPDATE, DELETE). Only works if writes are enabled.

    Args:
        sql: SQL statement to execute.
        database: Name of the database within the connection (optional).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        ExecuteInput(sql=sql, database=database, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        cm = _get_manager(ctx)

        if not cm.allow_writes:
            return _error("Write operations are disabled. Set allow_writes=True in config to enable.")

        if adapter._is_read_only_query(sql):
            return _error("Use the 'query' tool for SELECT statements.")

        affected = adapter.execute_write(sql, database=database)
        return f"OK. {affected} row(s) affected."
    except Exception as e:
        logger.exception("execute failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def sample_rows(
    table: str,
    limit: int = 5,
    database: str | None = None,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Get a sample of rows from a table to understand its data.

    Args:
        table: Table name.
        limit: Number of rows to sample (default: 5, max: 20).
        database: Name of the database within the connection (optional).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        SampleRowsInput(table=table, limit=limit, database=database, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        cm = _get_manager(ctx)
        limit = min(limit, 20)
        qtable = quote_identifier(table)
        result = adapter.execute_query(
            f"SELECT * FROM {qtable} LIMIT {limit}", max_rows=limit, timeout=cm.query_timeout
        )

        if cm.mask_sensitive:
            result.rows = mask_sensitive_columns(result.columns, result.rows)

        return result.to_table(max_rows=limit)
    except RuntimeError as e:
        return _error(str(e))
    except Exception as e:
        logger.exception("sample_rows failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def search_tables(
    keyword: str,
    database: str | None = None,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Search for tables or columns matching a keyword.

    Args:
        keyword: Keyword to search for in table and column names.
        database: Name of the database within the connection (optional).
        connection_name: Name of the database connection (default: "default").
    """
    try:
        SearchTablesInput(keyword=keyword, database=database, connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        keyword_lower = keyword.lower()
        matches = []

        for table_name in adapter.list_tables(database):
            if keyword_lower in table_name.lower():
                matches.append(f"Table: {table_name}")

            info = adapter.get_table_info(table_name, database)
            for col in info.columns:
                if keyword_lower in col["name"].lower():
                    matches.append(f"  {table_name}.{col['name']} ({col['type']})")

        return "\n".join(matches) if matches else f"No matches for '{keyword}'."
    except Exception as e:
        logger.exception("search_tables failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def schema_diff(
    source_connection: str,
    target_connection: str,
    table_name: str = "",
    ctx: Context | None = None,
) -> str:
    """Compare schemas between two database connections.

    Args:
        source_connection: Source connection name.
        target_connection: Target connection name.
        table_name: Optional table name to diff. If empty, diff all tables.
    """
    try:
        SchemaDiffInput(source_connection=source_connection, target_connection=target_connection, table_name=table_name)
        cm = _get_manager(ctx)
        source = cm.get(source_connection)
        target = cm.get(target_connection)

        result = diff_schemas(
            source,
            target,
            table_name=table_name if table_name else None,
        )
        return json.dumps(result, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.exception("schema_diff failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def check_health(
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Check database health: latency, table count, row count, largest tables.

    Args:
        connection_name: Name of the database connection (default: "default").
    """
    try:
        CheckHealthInput(connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        result = adapter.get_health()
        result["connection_name"] = connection_name
        return json.dumps(result, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.exception("check_health failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def generate_er_diagram(
    connection_name: str = "default",
    format: str = "mermaid",
    ctx: Context | None = None,
) -> str:
    """Generate an ER (Entity-Relationship) diagram in Mermaid format.

    Args:
        connection_name: Name of the database connection (default: "default").
        format: Output format. Currently only 'mermaid' is supported.
    """
    try:
        GenerateERDiagramInput(connection_name=connection_name, format=format)
        adapter = _get_adapter(ctx, connection_name)
        return _generate_er_diagram(adapter, format=format)
    except Exception as e:
        logger.exception("generate_er_diagram failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def explain_query(
    query: str,
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Explain the execution plan for a SELECT query.

    Args:
        query: SQL SELECT or WITH...SELECT statement to explain.
        connection_name: Name of the database connection (default: "default").
    """
    try:
        ExplainQueryInput(query=query, connection_name=connection_name)
        if not is_read_only_query(query):
            return _error("Only SELECT or WITH...SELECT queries can be explained.")

        adapter = _get_adapter(ctx, connection_name)
        return adapter.explain(query.strip().rstrip(";"))
    except Exception as e:
        logger.exception("explain_query failed")
        return _error(str(e))


@mcp.tool(annotations=_READ_ONLY_TOOL)
def diagnose_connection(
    connection_name: str = "default",
    ctx: Context | None = None,
) -> str:
    """Diagnose a database connection with detailed status and troubleshooting hints.

    Args:
        connection_name: Name of the database connection (default: "default").
    """
    try:
        DiagnoseConnectionInput(connection_name=connection_name)
        adapter = _get_adapter(ctx, connection_name)
        result = adapter.diagnose_connection()
        result["connection_name"] = connection_name
        return json.dumps(result, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.exception("diagnose_connection failed")
        return _error(str(e))


# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------


@mcp.resource("db://databases")
def resource_databases(ctx: Context) -> str:
    """List all configured databases."""
    cm = _get_manager(ctx)
    connections = cm.list_all()
    if not connections:
        return "No databases configured."
    lines = []
    for conn in connections:
        if conn["status"] == "connected":
            lines.append(f"- {conn['name']} ({conn['type']}) — {conn['status']}")
        else:
            lines.append(f"- {conn['name']} — {conn['status']}: {conn.get('error', 'unknown')}")
    return "\n".join(lines)


AUDIT_SCHEMA_SQL = """CREATE TABLE mergewall_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    repo TEXT NOT NULL,
    pr_number INTEGER,
    merge_decision TEXT NOT NULL,
    risk_score INTEGER NOT NULL,
    finding_count INTEGER NOT NULL,
    findings_json TEXT,
    policy_config TEXT,
    created_at TEXT DEFAULT (datetime('now'))
);"""


@mcp.resource("db://mergewall_audit_schema")
def resource_mergewall_audit_schema() -> str:
    """Return the suggested Mergewall audit table schema."""
    return AUDIT_SCHEMA_SQL


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main():
    """Run the MCP server."""
    mcp.run()


if __name__ == "__main__":
    main()
