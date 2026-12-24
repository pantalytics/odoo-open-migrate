"""Every MCP tool carries a title and its read/write hints: the Claude
connector directory requires them, and MCP Pro forwards these tools."""

import asyncio
from unittest.mock import MagicMock

from odoo_open_migrate.server.mcp import create_mcp


def _tools():
    built = create_mcp(MagicMock(), MagicMock(), protected=False)
    app = next(x for x in built if hasattr(x, "list_tools"))
    return asyncio.run(app.list_tools())


def test_every_tool_has_a_title_and_hints():
    for tool in _tools():
        hints = tool.annotations.model_dump(by_alias=True, exclude_none=True)
        assert tool.title, tool.name
        assert "readOnlyHint" in hints and "destructiveHint" in hints, tool.name


def test_only_reads_are_read_only_and_deletes_are_destructive():
    by_name = {t.name: t.annotations.model_dump(by_alias=True) for t in _tools()}
    assert by_name["migrate_status"]["readOnlyHint"] is True
    assert by_name["migrate_delete"]["destructiveHint"] is True
    assert by_name["migrate_approve_fix"]["destructiveHint"] is True
    assert by_name["migrate_upload"]["readOnlyHint"] is False
    assert by_name["migrate_upload"]["openWorldHint"] is True
