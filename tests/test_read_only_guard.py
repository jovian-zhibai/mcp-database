"""Tests for the read-only SQL guard (defence in depth on top of read-only sessions)."""

import sqlite3
import tempfile
from pathlib import Path

import pytest

from mcp_database.adapters.base import is_read_only_query
from mcp_database.adapters.sqlite import SQLiteAdapter

ALLOWED = [
    "SELECT * FROM users",
    "select 1",
    "  SELECT count(*) FROM t  ",
    "SHOW TABLES",
    "DESCRIBE users",
    "EXPLAIN SELECT 1",
    "WITH x AS (SELECT 1) SELECT * FROM x",
    "PRAGMA table_info(users)",
    "SELECT * FROM updates",            # identifier, not a keyword
    "SELECT 'delete from users'",       # string literal
    'SELECT "delete" FROM t',           # quoted identifier
    "SELECT * FROM t WHERE name = 'drop table x'",
]

BLOCKED = [
    "DROP TABLE users",
    "INSERT INTO users VALUES (1)",
    "UPDATE users SET a = 1",
    "DELETE FROM users",
    "CREATE TABLE x (a int)",
    "ALTER TABLE users ADD b int",
    "ATTACH DATABASE '/tmp/evil.db' AS evil",
    "VACUUM INTO '/tmp/copy.db'",
    "/* c */ DROP TABLE users",
    "SELECT 1; DROP TABLE users",                      # stacked
    "SELECT 1 ; DROP TABLE users",
    "WITH x AS (SELECT 1) DELETE FROM users",          # CTE-wrapped write
    "WITH x AS (SELECT 1) UPDATE users SET a = 1",
    "WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x",
    "EXPLAIN DELETE FROM users",
    "PRAGMA writable_schema = 1",
    "PRAGMA journal_mode = WAL",
    "SELECT * INTO OUTFILE '/tmp/x' FROM users",
    "SELECT * FROM users INTO DUMPFILE '/tmp/x'",
    "CALL some_proc()",
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allows_read_only(sql):
    assert is_read_only_query(sql) is True


@pytest.mark.parametrize("sql", BLOCKED)
def test_blocks_writes(sql):
    assert is_read_only_query(sql) is False


def test_empty_is_allowed():
    assert is_read_only_query("") is True
    assert is_read_only_query("   ") is True


@pytest.fixture()
def sample_db():
    path = tempfile.mktemp(suffix=".db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany("INSERT INTO users (name) VALUES (?)", [("alice",), ("bob",)])
    conn.commit()
    conn.close()
    yield path
    Path(path).unlink(missing_ok=True)


def test_read_only_session_blocks_cte_delete(sample_db):
    """Even if the text guard is bypassed, the SQLite read-only session must refuse the write."""
    adapter = SQLiteAdapter(sample_db, read_only=True)
    adapter.connect()
    try:
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            adapter.execute_query("WITH x AS (SELECT 1) DELETE FROM users")
        rows = adapter.execute_query("SELECT count(*) AS n FROM users").rows
        assert rows[0][0] == 2
    finally:
        adapter.disconnect()


def test_write_session_allows_write(sample_db):
    adapter = SQLiteAdapter(sample_db, read_only=False)
    adapter.connect()
    try:
        adapter.execute_query("INSERT INTO users (name) VALUES ('carol')")
        rows = adapter.execute_query("SELECT count(*) AS n FROM users").rows
        assert rows[0][0] == 3
    finally:
        adapter.disconnect()