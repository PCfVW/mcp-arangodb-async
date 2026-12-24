"""End-to-end tests for recovery attachment at the call_tool tail (mocked DB)."""

import importlib
import json
from unittest.mock import MagicMock, patch

import pytest
from arango import exceptions as ax
from arango.request import Request
from arango.response import Response

from mcp_arangodb_async import entry
from mcp_arangodb_async.entry import server
from mcp_arangodb_async.errors import ErrorCode
from mcp_arangodb_async.recovery import store as store_mod
from mcp_arangodb_async.recovery.finalize import finalize
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

# the package re-exports the function `resolve`, which shadows the submodule attribute
resolve_mod = importlib.import_module("mcp_arangodb_async.recovery.resolve")


def server_exc(cls, error_code=None, http_code=400):
    resp = Response("get", "http://x/_api/y", {}, http_code, "status", "")
    resp.error_code = error_code
    resp.error_message = "synthetic"
    return cls(resp, Request(method="get", endpoint="/_api/y"))


async def _call(name, args, db):
    with patch.object(server, "request_context") as ctx:
        ctx.lifespan_context = {"db": db, "client": MagicMock()}
        res = await server._handlers["call_tool"](name, args)
    assert isinstance(res, list) and len(res) == 1
    return res[0], json.loads(res[0].text)


def _db_raising(exc):
    db = MagicMock()
    db.aql.execute.side_effect = exc
    db.collection.return_value.add_index.side_effect = exc
    db.collection.return_value.add_persistent_index.side_effect = exc
    db.has_collection.return_value = True
    return db


@pytest.fixture
def empty_default_store(tmp_path):
    """Make the resolver's lazily loaded default store a missing-file (empty) store."""
    with patch.object(store_mod, "STORE_PATH", tmp_path / "absent.yaml"):
        resolve_mod._default_store.cache_clear()
        yield
    resolve_mod._default_store.cache_clear()


@pytest.mark.asyncio
async def test_parity_through_call_tool():
    """T9: one witness exception through two tools gives identical code, severity, recovery."""
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    seen = []
    for tool, args in (
        ("arango_query", {"query": "RETURN 1"}),
        ("arango_create_index", {"collection": "c", "type": "persistent", "fields": ["a"]}),
    ):
        block, out = await _call(tool, args, _db_raising(exc))
        assert block.type == "text"
        seen.append((out["code"], out["severity"], out.get("recovery")))
    assert seen[0] == seen[1]
    code, sev, rec = seen[0]
    assert (code, sev) == ("collection.not_found", "usage")
    assert rec["next_tools"] and all(set(s) == {"tool", "why"} for s in rec["next_tools"])
    assert "escalate" not in rec and "example" not in rec


@pytest.mark.asyncio
async def test_store_missing_keeps_error(empty_default_store):
    """T14: a missing store leaves code, severity and the original error intact."""
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    _, out = await _call("arango_query", {"query": "RETURN 1"}, _db_raising(exc))
    assert out["code"] == "collection.not_found" and out["severity"] == "usage"
    assert out["error"] == f"Database operation failed: {exc}"
    assert "recovery" not in out


@pytest.mark.asyncio
async def test_malformed_store_keeps_error(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("- code: [unterminated\n")
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    with patch.object(store_mod, "STORE_PATH", bad):
        resolve_mod._default_store.cache_clear()
        try:
            _, out = await _call("arango_query", {"query": "RETURN 1"}, _db_raising(exc))
        finally:
            resolve_mod._default_store.cache_clear()
    assert out["code"] == "collection.not_found" and "recovery" not in out
    assert out["error"] == f"Database operation failed: {exc}"


def test_finalize_idempotent():
    failed = {"error": "x", "code": "collection.not_found"}
    once = finalize(failed, "arango_query")
    assert "recovery" in once and "recovery" not in failed  # input not mutated
    assert finalize(once, "arango_query") == once
    handler_made = {"error": "x", "code": "collection.not_found", "recovery": {"fix": "mine"}}
    assert finalize(handler_made, "arango_query") is handler_made


def test_finalize_trigger_and_silent_codes():
    assert finalize({"error": "boom"}, "arango_query") == {"error": "boom"}  # no code, no trigger
    assert finalize({"code": "aql.invalid"}, "arango_query")["recovery"]["fix"]  # code alone triggers
    for code in ("db.operation_failed", "internal.unexpected"):
        d = {"error": "x", "code": code}
        assert finalize(d, "arango_query") == d
    assert finalize({"code": "no.such_code"}, "arango_query") == {"code": "no.such_code"}
    assert finalize([1], "arango_query") == [1]


def test_escalate_only_when_true_and_next_tools_shape():
    out = finalize({"code": "server.component_unavailable"}, "arango_query")
    assert out["recovery"]["escalate"] is True and out["recovery"]["next_tools"] == []
    out = finalize({"code": "db.unavailable"}, "arango_list_collections")
    assert out["recovery"]["escalate"] is True
    assert [s["tool"] for s in out["recovery"]["next_tools"]][0] == "arango_database_status"


def test_finalize_containment_returns_original_on_raise():
    failed = {"error": "x", "code": "collection.not_found"}
    with patch("mcp_arangodb_async.recovery.finalize.resolve", side_effect=RuntimeError("boom")):
        assert finalize(failed, "arango_query") == failed


@pytest.mark.asyncio
async def test_classifier_raising_yields_internal_unexpected():
    reg = TOOL_REGISTRY["arango_list_collections"]
    with patch.object(reg, "handler", MagicMock(side_effect=RuntimeError("escaped"))), patch.object(
        entry, "classify_exception", side_effect=RuntimeError("boom")
    ):
        _, out = await _call("arango_list_collections", {}, MagicMock())
    assert out["code"] == "internal.unexpected"
    assert out["severity"] == "server" and out["code_chain"] == ["internal.unexpected"]
    assert out["error"] == "escaped" and out["tool"] == "arango_list_collections"
    assert "recovery" not in out


@pytest.mark.asyncio
async def test_finalize_raising_in_call_tool_returns_original_dict():
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    with patch("mcp_arangodb_async.recovery.finalize.resolve", side_effect=RuntimeError("boom")):
        _, out = await _call("arango_query", {"query": "RETURN 1"}, _db_raising(exc))
    assert list(out) == ["error", "type", "code", "severity", "code_chain"]


@pytest.mark.asyncio
async def test_single_block_no_is_error_and_success_untouched():
    db = MagicMock()
    db.collections.return_value = [{"name": "c", "type": "document", "system": False}]
    block, out = await _call("arango_list_collections", {}, db)
    assert "code" not in out and "recovery" not in out
    assert not hasattr(block, "isError")
    block, out = await _call("arango_query", {}, MagicMock())  # ValidationError path: no code
    assert out["error"] == "ValidationError" and "recovery" not in out


@pytest.mark.asyncio
async def test_t12_usage_snapshot_includes_recovery_last():
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    block, out = await _call("arango_query", {"query": "RETURN 1"}, _db_raising(exc))
    assert list(out) == ["error", "type", "code", "severity", "code_chain", "recovery"]
    assert out["severity"] == "usage"
    assert out["recovery"]["next_tools"][0] == {
        "tool": "arango_list_collections",
        "why": "Shows which collections exist, to find the right name.",
    }


def test_no_session_or_counter_state_in_finalize():
    import inspect

    assert not {"session", "counter", "attempts"} & set(inspect.signature(finalize).parameters)
