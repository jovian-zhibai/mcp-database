"""MySQL database adapter."""

from __future__ import annotations

from typing import Any

from mcp_database.adapters.base import DatabaseAdapter, QueryResult, TableInfo, is_read_only_query


def _quote_mysql(name: str) -> str:
    return f"`{name.replace('`', '``')}`"


class MySQLAdapter(DatabaseAdapter):
    """Adapter for MySQL databases."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 3306,
        user: str = "root",
        password: str = "",
        database: str = "",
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
            import pymysql
        except ImportError:
            raise ImportError("pymysql is required for MySQL. Install with: pip install 'mcp-database[mysql]'")
        ssl_params: dict = {}
        if self.ssl:
            ssl_params["ssl"] = {}
            if self.ssl_ca:
                ssl_params["ssl"]["ca"] = self.ssl_ca
            if self.ssl_cert:
                ssl_params["ssl"]["cert"] = self.ssl_cert
            if self.ssl_key:
                ssl_params["ssl"]["key"] = self.ssl_key
        self._conn = pymysql.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            database=self.default_database or None,
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            **ssl_params,
        )
        if self.read_only:
            cur = self._conn.cursor()
            cur.execute("SET SESSION TRANSACTION READ ONLY")
            cur.close()

    def disconnect(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def test_connection(self) -> bool:
        try:
            if not self._conn:
                return False
            cur = self._conn.cursor()
            cur.execute("SELECT 1")
            cur.close()
            return True
        except Exception:  # noqa: BLE001 - health check must not leak driver errors
            return False

    def list_databases(self) -> list[str]:
        cur = self._get_conn().cursor()
        cur.execute("SHOW DATABASES")
        rows = cur.fetchall()
        cur.close()
        return [r["Database"] for r in rows]

    def _table_ref(self, table: str, database: str | None = None) -> str:
        qtable = _quote_mysql(table)
        return f"{_quote_mysql(database)}.{qtable}" if database else qtable

    def list_tables(self, database: str | None = None) -> list[str]:
        conn = self._get_conn()
        cur = conn.cursor()
        if database:
            cur.execute(f"SHOW TABLES FROM {_quote_mysql(database)}")
        else:
            cur.execute("SHOW TABLES")
        rows = cur.fetchall()
        cur.close()
        return [next(iter(r.values())) for r in rows]

    def get_table_info(self, table: str, database: str | None = None) -> TableInfo:
        conn = self._get_conn()
        cur = conn.cursor()

        table_ref = self._table_ref(table, database)

        # Get columns
        cur.execute(f"DESCRIBE {table_ref}")
        col_rows = cur.fetchall()
        columns = [
            {
                "name": r["Field"],
                "type": r["Type"],
                "nullable": r["Null"] == "YES",
                "default": r["Default"],
                "primary_key": r["Key"] == "PRI",
            }
            for r in col_rows
        ]

        # Get row count
        cur.execute(f"SELECT COUNT(*) as cnt FROM {table_ref}")
        row_count = cur.fetchone()["cnt"]

        # Get create SQL
        cur.execute(f"SHOW CREATE TABLE {table_ref}")
        create_row = cur.fetchone()
        create_sql = create_row.get("Create Table") if create_row else None

        cur.close()
        return TableInfo(name=table, columns=columns, row_count=row_count, create_sql=create_sql)

    def get_schema(self, database: str | None = None) -> str:
        tables = self.list_tables(database)
        parts = []
        for table in tables:
            info = self.get_table_info(table, database)
            if info.create_sql:
                parts.append(info.create_sql)
            else:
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
        """Get column definitions via DESCRIBE."""
        conn = self._get_conn()
        cur = conn.cursor()
        table_ref = self._table_ref(table, database)
        cur.execute(f"DESCRIBE {table_ref}")
        rows = cur.fetchall()
        cur.close()

        return [
            {
                "name": r["Field"],
                "type": r["Type"],
                "nullable": r["Null"] == "YES",
                "default": r["Default"],
                "primary_key": r["Key"] == "PRI",
            }
            for r in rows
        ]

    def get_indexes(self, table: str, database: str | None = None) -> list[dict]:
        """Get indexes via SHOW INDEX."""
        conn = self._get_conn()
        cur = conn.cursor()
        table_ref = self._table_ref(table, database)
        cur.execute(f"SHOW INDEX FROM {table_ref}")
        rows = cur.fetchall()
        cur.close()

        # Group by index name
        idx_map: dict[str, dict] = {}
        for r in rows:
            name = r["Key_name"]
            if name == "PRIMARY":
                continue
            if name not in idx_map:
                idx_map[name] = {
                    "name": name,
                    "columns": [],
                    "unique": not r["Non_unique"],
                }
            idx_map[name]["columns"].append(r["Column_name"])

        return list(idx_map.values())

    def get_constraints(self, table: str, database: str | None = None) -> list[dict]:
        """Get foreign keys from information_schema."""
        conn = self._get_conn()
        cur = conn.cursor()
        db_filter = database or self.default_database
        cur.execute(
            "SELECT column_name, referenced_table_name, referenced_column_name, constraint_name "
            "FROM information_schema.key_column_usage "
            "WHERE table_name = %s AND table_schema = %s AND referenced_table_name IS NOT NULL",
            (table, db_filter),
        )
        rows = cur.fetchall()
        cur.close()

        return [
            {
                "name": r["constraint_name"] or f"fk_{r['column_name']}",
                "type": "FK",
                "columns": [r["column_name"]],
                "ref_table": r["referenced_table_name"],
                "ref_columns": [r["referenced_column_name"]],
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
            cur.execute(f"SELECT COUNT(*) FROM {_quote_mysql(table)}")
            row = cur.fetchone()
            rows = next(iter(row.values())) if isinstance(row, dict) else row[0]
            total_rows += rows
            largest_tables.append({"name": table, "rows": rows})

        cur.close()

        # Sort by rows descending, take top 5
        largest_tables.sort(key=lambda x: x["rows"], reverse=True)
        for entry in largest_tables[:5]:
            entry["estimated_size"] = f"{entry['rows'] * 1.0:.1f} KB"  # rough estimate

        return {
            "status": "healthy",
            "database_type": self.db_type,
            "tables_count": tables_count,
            "total_rows": total_rows,
            "largest_tables": largest_tables[:5],
            "connection_latency_ms": round(latency, 2),
        }

    def explain(self, query: str) -> str:
        conn = self._get_conn()
        if not is_read_only_query(query):
            return "Error: Only SELECT or WITH...SELECT queries can be explained."
        cur = conn.cursor()
        cur.execute(f"EXPLAIN FORMAT=JSON {query}")
        row = cur.fetchone()
        cur.close()
        if row:
            import json

            return json.dumps(next(iter(row.values())), indent=2, ensure_ascii=False)
        return "No plan available."

    def diagnose_connection(self) -> dict:
        import time

        masked_url = f"mysql://{self.user}:***@{self.host}:{self.port}/{self.default_database}"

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
            if self.password:
                msg = msg.replace(self.password, "***")
            hints = []
            if "can't connect" in msg.lower() or "connection refused" in msg.lower():
                hints.append(f"Connection refused — is MySQL running on {self.host}:{self.port}?")
                hints.append("Hint: Check if the host is reachable and the port is correct")
            elif "access denied" in msg.lower():
                hints.append("Authentication failed — check username and password")
            result["status"] = "failed"
            result["errors"] = [msg] + hints
            return result

        try:
            with self._conn.cursor() as cur:
                start = time.monotonic()
                cur.execute("SELECT 1")
                result["latency_ms"] = round((time.monotonic() - start) * 1000, 2)
                cur.execute("SELECT VERSION()")
                result["server_version"] = cur.fetchone()["VERSION()"]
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
        cur = conn.cursor()
        if database:
            cur.execute(f"USE {_quote_mysql(database)}")
        cur.execute(f"SET MAX_EXECUTION_TIME = {timeout * 1000}")
        cur.execute(sql)
        columns = [desc[0] for desc in cur.description] if cur.description else []
        all_rows = cur.fetchall()
        row_count = len(all_rows)
        truncated = row_count > max_rows
        rows = [[row.get(c) for c in columns] for row in all_rows[:max_rows]]
        cur.close()
        return QueryResult(columns=columns, rows=rows, row_count=row_count, truncated=truncated)

    def execute_write(self, sql: str, database: str | None = None) -> int:
        if self.read_only:
            raise NotImplementedError("MySQL adapter is in read-only mode. Set read_only=False to enable writes.")
        conn = self._get_conn()
        cur = conn.cursor()
        if database:
            cur.execute(f"USE {_quote_mysql(database)}")
        cur.execute(sql)
        affected = cur.rowcount
        conn.commit()
        cur.close()
        return affected

    @property
    def db_type(self) -> str:
        return "mysql"

    def _get_conn(self) -> Any:
        if not self._conn:
            raise RuntimeError("Not connected. Call connect() first.")
        return self._conn
