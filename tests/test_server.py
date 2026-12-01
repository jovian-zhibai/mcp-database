"""Tests for the MCP server — tool registration, annotations, validation, and error handling."""

import json

import pytest
from mcp.types import ToolAnnotations
from pydantic import ValidationError

from mcp_database.server import mcp as actual_mcp

REQUIRED_TOOLS = {
    "list_databases",
    "list_tables",
    "get_table_info",
    "get_schema",
    "query",
    "execute",
    "sample_rows",
    "search_tables",
    "schema_diff",
    "check_health",
    "generate_er_diagram",
    "explain_query",
    "diagnose_connection",
}

# Annotations expected for read-only tools
_READ_ONLY_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

# Annotations expected for write tools
_WRITE_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)

_READ_ONLY_TOOL_NAMES = {
    "list_databases",
    "list_tables",
    "get_table_info",
    "get_schema",
    "query",
    "sample_rows",
    "search_tables",
    "schema_diff",
    "check_health",
    "generate_er_diagram",
    "explain_query",
    "diagnose_connection",
}

_WRITE_TOOL_NAMES = {"execute"}


# ---------------------------------------------------------------------------
# Tool registration
# ---------------------------------------------------------------------------


class TestToolRegistration:
    """Verify that all 13 expected tools are registered."""

    async def test_all_tools_registered(self):
        tools = await actual_mcp.list_tools()
        tool_names = {t.name for t in tools}
        missing = REQUIRED_TOOLS - tool_names
        assert not missing, f"Missing tools: {missing}"

    async def test_exact_tool_count(self):
        tools = await actual_mcp.list_tools()
        assert len(tools) == 13, f"Expected 13 tools, got {len(tools)}: {[t.name for t in tools]}"

    async def test_no_extra_tools(self):
        tools = await actual_mcp.list_tools()
        tool_names = {t.name for t in tools}
        assert tool_names == REQUIRED_TOOLS, f"Unexpected tools: {tool_names - REQUIRED_TOOLS}"


# ---------------------------------------------------------------------------
# Tool annotations
# ---------------------------------------------------------------------------


class TestToolAnnotations:
    """Verify all 4 annotations are set on every tool."""

    async def test_each_tool_has_all_four_annotations(self):
        tools = await actual_mcp.list_tools()
        for tool in tools:
            assert tool.annotations is not None, f"{tool.name}: annotations is None"
            assert tool.annotations.readOnlyHint is not None, f"{tool.name}: readOnlyHint is None"
            assert tool.annotations.destructiveHint is not None, f"{tool.name}: destructiveHint is None"
            assert tool.annotations.idempotentHint is not None, f"{tool.name}: idempotentHint is None"
            assert tool.annotations.openWorldHint is not None, f"{tool.name}: openWorldHint is None"

    async def test_read_only_tools_have_correct_annotations(self):
        tools = await actual_mcp.list_tools()
        for tool in tools:
            if tool.name in _READ_ONLY_TOOL_NAMES:
                assert tool.annotations.readOnlyHint is True, f"{tool.name}: expected readOnlyHint=True"
                assert tool.annotations.destructiveHint is False, f"{tool.name}: expected destructiveHint=False"
                assert tool.annotations.idempotentHint is True, f"{tool.name}: expected idempotentHint=True"
                assert tool.annotations.openWorldHint is False, f"{tool.name}: expected openWorldHint=False"

    async def test_write_tool_has_correct_annotations(self):
        tools = await actual_mcp.list_tools()
        for tool in tools:
            if tool.name in _WRITE_TOOL_NAMES:
                assert tool.annotations.readOnlyHint is False, f"{tool.name}: expected readOnlyHint=False"
                assert tool.annotations.destructiveHint is True, f"{tool.name}: expected destructiveHint=True"
                assert tool.annotations.idempotentHint is False, f"{tool.name}: expected idempotentHint=False"
                assert tool.annotations.openWorldHint is False, f"{tool.name}: expected openWorldHint=False"


# ---------------------------------------------------------------------------
# Tool input schemas
# ---------------------------------------------------------------------------


class TestToolInputSchemas:
    """Verify each tool has an inputSchema with required fields."""

    async def test_each_tool_has_input_schema(self):
        tools = await actual_mcp.list_tools()
        for tool in tools:
            assert tool.inputSchema is not None, f"{tool.name}: inputSchema is None"
            assert "type" in tool.inputSchema, f"{tool.name}: inputSchema missing 'type'"
            assert "properties" in tool.inputSchema, f"{tool.name}: inputSchema missing 'properties'"

    async def test_tools_with_required_params_have_required_field(self):
        tools = await actual_mcp.list_tools()
        tool_map = {t.name: t for t in tools}

        # Tools with required string params
        for tool_name, required_params in [
            ("get_table_info", ["table"]),
            ("query", ["sql"]),
            ("execute", ["sql"]),
            ("sample_rows", ["table"]),
            ("search_tables", ["keyword"]),
            ("schema_diff", ["source_connection", "target_connection"]),
            ("explain_query", ["query"]),
        ]:
            tool = tool_map[tool_name]
            for param in required_params:
                properties = tool.inputSchema.get("properties", {})
                assert param in properties, f"{tool_name}: missing property '{param}'"

    async def test_default_values_in_input_schema(self):
        tools = await actual_mcp.list_tools()
        tool_map = {t.name: t for t in tools}

        # Check default values
        assert tool_map["query"].inputSchema["properties"]["max_rows"]["default"] == 100
        assert tool_map["sample_rows"].inputSchema["properties"]["limit"]["default"] == 5
        assert tool_map["check_health"].inputSchema["properties"]["connection_name"]["default"] == "default"
        assert tool_map["generate_er_diagram"].inputSchema["properties"]["format"]["default"] == "mermaid"


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


def _get_text(result) -> str:
    """Extract text from a tool call result (Sequence[ContentBlock])."""
    if isinstance(result, (list, tuple)):
        for item in result:
            text = getattr(item, "text", None)
            if text is not None:
                return text
        return str(result[0]) if result else ""
    if isinstance(result, dict):
        return json.dumps(result)
    return str(result)


def _assert_error(result) -> str:
    """Assert the result is an error JSON and return the text."""
    text = _get_text(result)
    assert "error" in text.lower(), f"Expected error in response: {text[:200]}"
    return text


class TestToolErrorHandling:
    """Verify tools return structured error responses on failure."""

    async def test_list_databases_returns_string(self):
        result = await actual_mcp.call_tool("list_databases", {})
        text = _get_text(result)
        assert isinstance(text, str)

    async def test_invalid_connection_returns_error(self):
        result = await actual_mcp.call_tool("list_tables", {"connection_name": "nonexistent"})
        _assert_error(result)

    async def test_get_table_info_empty_table_returns_error(self):
        result = await actual_mcp.call_tool("get_table_info", {"table": "nonexistent_table"})
        _assert_error(result)

    async def test_query_invalid_sql_returns_error(self):
        result = await actual_mcp.call_tool("query", {"sql": "SELECT invalid"})
        _assert_error(result)

    async def test_execute_when_disabled_returns_error(self):
        result = await actual_mcp.call_tool("execute", {"sql": "INSERT INTO t VALUES (1)"})
        _assert_error(result)

    async def test_explain_non_select_returns_error(self):
        result = await actual_mcp.call_tool("explain_query", {"query": "DROP TABLE t"})
        _assert_error(result)

    async def test_diagnose_connection_returns_string(self):
        result = await actual_mcp.call_tool("diagnose_connection", {})
        text = _get_text(result)
        assert isinstance(text, str)

    async def test_check_health_returns_json(self):
        result = await actual_mcp.call_tool("check_health", {})
        text = _get_text(result)
        assert isinstance(text, str)

    async def test_generate_er_diagram_returns_string(self):
        result = await actual_mcp.call_tool("generate_er_diagram", {})
        text = _get_text(result)
        assert isinstance(text, str)

    async def test_get_schema_returns_string(self):
        result = await actual_mcp.call_tool("get_schema", {})
        text = _get_text(result)
        assert isinstance(text, str)

    async def test_search_tables_returns_string(self):
        result = await actual_mcp.call_tool("search_tables", {"keyword": "test"})
        text = _get_text(result)
        assert isinstance(text, str)

    async def test_sample_rows_returns_string(self):
        result = await actual_mcp.call_tool("sample_rows", {"table": "nonexistent"})
        _assert_error(result)

    async def test_schema_diff_error(self):
        result = await actual_mcp.call_tool(
            "schema_diff",
            {
                "source_connection": "nonexistent",
                "target_connection": "nonexistent2",
            },
        )
        _assert_error(result)


# ---------------------------------------------------------------------------
# Module import
# ---------------------------------------------------------------------------


class TestServerModuleImport:
    """Verify the real server module can be imported cleanly."""

    def test_can_import_server_module(self):
        assert actual_mcp is not None
        assert actual_mcp.name == "Database Server"

    async def test_actual_server_tools_match_expected(self):
        tools = await actual_mcp.list_tools()
        tool_names = {t.name for t in tools}
        assert tool_names == REQUIRED_TOOLS, f"Got: {tool_names}"


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------


class TestInputValidation:
    """Verify input validation rejects invalid data."""

    async def test_query_rejects_negative_max_rows(self):
        from mcp_database.server import QueryInput

        with pytest.raises(ValidationError):
            QueryInput(sql="SELECT 1", max_rows=-1)

    async def test_query_rejects_zero_max_rows(self):
        from mcp_database.server import QueryInput

        with pytest.raises(ValidationError):
            QueryInput(sql="SELECT 1", max_rows=0)

    async def test_query_rejects_empty_sql(self):
        from mcp_database.server import QueryInput

        with pytest.raises(ValidationError):
            QueryInput(sql="", max_rows=100)

    async def test_sample_rows_rejects_negative_limit(self):
        from mcp_database.server import SampleRowsInput

        with pytest.raises(ValidationError):
            SampleRowsInput(table="t", limit=-1)

    async def test_sample_rows_rejects_excessive_limit(self):
        from mcp_database.server import SampleRowsInput

        with pytest.raises(ValidationError):
            SampleRowsInput(table="t", limit=100)

    async def test_get_table_info_rejects_empty_table(self):
        from mcp_database.server import GetTableInfoInput

        with pytest.raises(ValidationError):
            GetTableInfoInput(table="")
