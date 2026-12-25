"""Every registered tool handler must route exceptions through handle_errors.

Before the fix, @handle_errors sat above @register_tool on most handlers, so
the registry stored the raw function and exceptions fell through to the
generic ``except`` in ``entry.call_tool`` (bare ``{error, tool}``, no ``type``).
"""

import mcp_arangodb_async.handlers  # noqa: F401  (populates TOOL_REGISTRY)
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

# Attribute set by handle_errors on the wrapper it returns.
ERROR_HANDLED_MARKER = "__error_handled__"


def test_all_registered_handlers_are_error_handled():
    assert TOOL_REGISTRY, "registry is empty; handlers module not imported"
    raw = sorted(
        name
        for name, reg in TOOL_REGISTRY.items()
        if not getattr(reg.handler, ERROR_HANDLED_MARKER, False)
    )
    assert not raw, f"{len(raw)} registry entries hold a raw handler: {raw}"


def test_formerly_raw_tool_returns_structured_error():
    """arango_query used to bypass handle_errors; now it returns type-tagged errors."""
    from unittest.mock import Mock

    db = Mock()
    db.aql.execute.side_effect = RuntimeError("boom")
    handler = TOOL_REGISTRY["arango_query"].handler

    result = handler(db, {"query": "RETURN 1"})

    # Additive: error/type unchanged; code fields added (Q-012 update).
    assert {k: result[k] for k in ("error", "type")} == {
        "error": "Operation failed: boom",
        "type": "RuntimeError",
    }
    assert set(result) == {"error", "type", "code", "severity", "code_chain"}


def test_no_registered_handler_is_double_wrapped():
    from mcp_arangodb_async.error_handling import handle_errors

    for name, reg in TOOL_REGISTRY.items():
        inner = getattr(reg.handler, "__wrapped__", None)
        assert not getattr(inner, ERROR_HANDLED_MARKER, False), f"{name} double wrapped"
        assert handle_errors(reg.handler) is reg.handler, f"{name} not idempotent"
