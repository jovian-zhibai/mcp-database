"""PostgreSQL database adapter."""

from __future__ import annotations

from typing import Any

from mcp_database.adapters.base import DatabaseAdapter, QueryResult, TableInfo, is_read_only_query, quote_identifier


class PostgreSQLAdapter(DatabaseAdapter):
    """Adapter for PostgreSQL databases."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 5432,
        user: str = "postgres",
        password: str = "",
        database: str = "postgres",
        read_only: bool = True,
        ssl: bool = False,
        ssl_ca: str = "",
        ssl_cert: str = "",
        ssl_key: str = "",
    ):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.default_database = database
        self.read_only = read_only
        self.ssl = ssl
        self.ssl_ca = ssl_ca
        self.ssl_cert = ssl_cert
        self.ssl_key = ssl_key
        self._conn: Any = None

    def connect(self) -> None:
        try:
            import psycopg2
        except ImportError:
            raise ImportError("psycopg2 is required for PostgreSQL. Install with: pip install 'mcp-database[postgres]'")
        sslmode = "require" if self.ssl else "disable"
        ssl_params: dict = {"sslmode": sslmode}
        if self.ssl_ca:
            ssl_params["sslrootcert"] = self.ssl_ca
        if self.ssl_cert:
            ssl_params["sslcert"] = self.ssl_cert
        if self.ssl_key:
            ssl_params["sslkey"] = self.ssl_key
        self._conn = psycopg2.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            dbname=self.default_database,
            **ssl_params,
        )
        if self.read_only:
            self._conn.set_session(readonly=True)

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def test_connection(self) -> bool:
        try:
            if not self._conn:
                return False
            with self._conn.cursor() as cur:
                cur.execute("SELECT 1")
            return True
        except Exception:  # noqa: BLE001 - health check must not leak driver errors
            return False

    def list_databases(self) -> list[str]:
        with self._get_conn().cursor() as cur:
            cur.execute("SELECT datname FROM pg_database WHERE datistemplate = false ORDER BY datname")
            return [r[0] for r in cur.fetchall()]

    def list_tables(self, database: str | None = None) -> list[str]:
        with self._get_conn().cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name"
            )
            return [r[0] for r in cur.fetchall()]

    def get_table_info(self, table: str, database: str | None = None) -> TableInfo:
        conn = self._get_conn()
        qtable = quote_identifier(table)

        with conn.cursor() as cur:
            # Get columns
            cur.execute(
                "SELECT column_name, data_type, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s "
                "ORDER BY ordinal_position",
                (table,),
            )
            col_rows = cur.fetchall()
            columns = [
                {
                    "name": r[0],
                    "type": r[1],
                    "nullable": r[2] == "YES",
                    "default": r[3],
                    "primary_key": False,
                }
                for r in col_rows
            ]

            # Get primary keys
            cur.execute(
                "SELECT a.attname FROM pg_index i "
                "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                "WHERE i.indrelid = %s::regclass AND i.indisprimary",
                (table,),
            )
            pk_cols = {r[0] for r in cur.fetchall()}
            for col in columns:
                if col["name"] in pk_cols:
                    col["primary_key"] = True

            # Get row count
            cur.execute(f"SELECT COUNT(*) FROM {qtable}")
            row_count = cur.fetchone()[0]

        # Get create SQL (PostgreSQL doesn't have a single CREATE TABLE statement)
        create_sql = None

        return TableInfo(name=table, columns=columns, row_count=row_count, create_sql=create_sql)

    def get_schema(self, database: str | None = None) -> str:
        tables = self.list_tables(database)
        parts = []
        for table in tables:
            info = self.get_table_info(table, database)
            col_lines = []
            for col in info.columns:
                parts_str = [col["type"]]
                if col["primary_key"]:
                    parts_str.append("PRIMARY KEY")
                if not col["nullable"]:
                    parts_str.append("NOT NULL")
                if col["default"] is not None:
                    parts_str.append(f"DEFAULT {col['default']}")
                col_lines.append(f"  {col['name']} {' '.join(parts_str)}")
            parts.append(f"CREATE TABLE {table} (\n" + ",\n".join(col_lines) + "\n);")
        return "\n\n".join(parts) if parts else "No tables found."

    def get_columns(self, table: str, database: str | None = None) -> list[dict]:
        """Get column definitions from information_schema."""
        conn = self._get_conn()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT column_name, data_type, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = %s "
                "ORDER BY ordinal_position",
                (table,),
            )
            rows = cur.fetchall()
            # Get primary keys
            cur.execute(
                "SELECT a.attname FROM pg_index i "
                "JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                "WHERE i.indrelid = %s::regclass AND i.indisprimary",
                (table,),
            )
            pk_cols = {r[0] for r in cur.fetchall()}

        return [
            {
                "name": r[0],
                "type": r[1],
                "nullable": r[2] == "YES",
                "default": r[3],
                "primary_key": r[0] in pk_cols,
            }
            for r in rows
        ]

    def get_indexes(self, table: str, database: str | None = None) -> list[dict]:
        """Get indexes from pg_indexes."""
        conn = self._get_conn()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE tablename = %s AND schemaname = 'public' "
                "AND indexname NOT LIKE '%_pkey'",
                (table,),
            )
            rows = cur.fetchall()

        result = []
        for r in rows:
            import re

            cols_match = re.search(r"\(([^)]+)\)", r[1])
            cols = [c.strip() for c in cols_match.group(1).split(",")] if cols_match else []
            result.append(
                {
                    "name": r[0],
                    "columns": cols,
                    "unique": "UNIQUE" in r[1].upper(),
                }
            )
        return result

    def get_constraints(self, table: str, database: str | None = None) -> list[dict]:
        """Get foreign key constraints from information_schema."""
        conn = self._get_conn()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT kcu.column_name, ccu.table_name AS foreign_table_name, "
                "ccu.column_name AS foreign_column_name, tc.constraint_name "
                "FROM information_schema.table_constraints AS tc "
                "JOIN information_schema.key_column_usage AS kcu "
                "  ON tc.constraint_name = kcu.constraint_name "
                "JOIN information_schema.constraint_column_usage AS ccu "
                "  ON ccu.constraint_name = tc.constraint_name "
                "WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_name = %s",
                (table,),
            )
            rows = cur.fetchall()

        return [
            {
                "name": r[3],
                "type": "FK",
                "columns": [r[0]],
                "ref_table": r[1],
                "ref_columns": [r[2]],
            }
            for r in rows
        ]

    def get_health(self) -> dict:
        import time

        conn = self._get_conn()
        cur = conn.cursor()
        start = time.monotonic()
        cur.execute("SELECT 1")
        latency = (time.monotonic() - start) * 1000

        tables = self.list_tables()
        tables_count = len(tables)
        total_rows = 0
        largest_tables: list[dict] = []

        for table in tables:
            qtable = quote_identifier(table)
            cur.execute(f"SELECT COUNT(*) FROM {qtable}")
            rows = cur.fetchone()[0]
            total_rows += rows
            cur.execute("SELECT pg_total_relation_size(%s::regclass)", (table,))
            size = cur.fetchone()[0] or 0
            largest_tables.append({"name": table, "rows": rows, "estimated_size_bytes": size})

        cur.close()

        # Sort by rows descending, take top 5
        largest_tables.sort(key=lambda x: x["rows"], reverse=True)
        for entry in largest_tables:
            size_bytes = entry.pop("estimated_size_bytes")
            entry["estimated_size"] = f"{size_bytes / 1024:.1f} KB"

        largest_tables = largest_tables[:5]

        return {
            "status": "healthy",
            "database_type": self.db_type,
            "tables_count": tables_count,
            "total_rows": total_rows,
            "largest_tables": largest_tables,
            "connection_latency_ms": round(latency, 2),
        }

    def explain(self, query: str) -> str:
        conn = self._get_conn()
        if not is_read_only_query(query):
            return "Error: Only SELECT or WITH...SELECT queries can be explained."
        cur = conn.cursor()
        cur.execute(f"EXPLAIN (FORMAT JSON) {query}")
        rows = cur.fetchall()
        cur.close()
        if rows and rows[0]:
            import json

            return json.dumps(rows[0][0], indent=2, ensure_ascii=False)
        return "No plan available."

    def diagnose_connection(self) -> dict:
        import time
        from urllib.parse import urlunparse

        # Build masked URL
        masked_url = urlunparse(
            ("postgres", f"{self.user}:***@{self.host}:{self.port}", f"/{self.default_database}", "", "", "")
        )

        result: dict[str, Any] = {
            "status": "unknown",
            "database_type": self.db_type,
            "url": masked_url,
            "read_only": self.read_only,
            "ssl": self.ssl,
            "errors": [],
            "tables_accessible": False,
        }

        try:
            if not self._conn:
                self.connect()
        except Exception as e:  # noqa: BLE001 - connection errors are reported to the caller
            msg = str(e)
            # Redact password from error message
            if self.password:
                msg = msg.replace(self.password, "***")
            hints = []
            if "could not connect" in msg.lower() or "connection refused" in msg.lower():
                hints.append(f"Connection refused — is PostgreSQL running on {self.host}:{self.port}?")
                hints.append("Hint: Check if the host is reachable and the port is correct")
            elif "password" in msg.lower():
                hints.append("Authentication failed — check username and password")
            elif "does not exist" in msg.lower():
                hints.append(f"Database '{self.default_database}' does not exist")
            result["status"] = "failed"
            result["errors"] = [msg] + hints
            return result

        try:
            with self._conn.cursor() as cur:
                start = time.monotonic()
                cur.execute("SELECT 1")
                result["latency_ms"] = round((time.monotonic() - start) * 1000, 2)
                cur.execute("SELECT version()")
                result["server_version"] = cur.fetchone()[0]
            result["status"] = "connected"
            result["tables_accessible"] = True
        except Exception as e:  # noqa: BLE001 - diagnostics report any driver failure
            result["status"] = "failed"
            result["errors"].append(str(e))

        return result

    def execute_query(
        self, sql: str, database: str | None = None, max_rows: int = 100, timeout: int = 30
    ) -> QueryResult:
        if not is_read_only_query(sql):
            raise RuntimeError("Only read-only queries (SELECT, SHOW, DESCRIBE, EXPLAIN, WITH, PRAGMA) are allowed.")
        conn = self._get_conn()
        with conn.cursor() as cur:
            cur.execute(f"SET statement_timeout = '{timeout}s'")
            cur.execute(sql)
            columns = [desc[0] for desc in cur.description] if cur.description else []
            all_rows = cur.fetchall()
            row_count = len(all_rows)
            truncated = row_count > max_rows
            rows = [list(row) for row in all_rows[:max_rows]]
        return QueryResult(columns=columns, rows=rows, row_count=row_count, truncated=truncated)

    def execute_write(self, sql: str, database: str | None = None) -> int:
        if self.read_only:
            raise NotImplementedError("PostgreSQL adapter is in read-only mode. Set read_only=False to enable writes.")
        conn = self._get_conn()
        with conn.cursor() as cur:
            cur.execute(sql)
            affected = cur.rowcount
        conn.commit()
        return affected

    @property
    def db_type(self) -> str:
        return "postgresql"

    def _get_conn(self) -> Any:
        if not self._conn:
            raise RuntimeError("Not connected. Call connect() first.")
        return self._conn
