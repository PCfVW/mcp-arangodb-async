"""Tests for the error taxonomy (errors.py)."""

from mcp_arangodb_async.errors import (
    PARENT,
    SEVERITY,
    ErrorCode,
    chain,
    severity,
)

DROPPED = {"tool.unknown", "tool.not_loaded"}


def test_error_code_set_is_17():
    values = {c.value for c in ErrorCode}
    assert len(ErrorCode) == 17
    assert not (values & DROPPED)
    assert {"schema.not_found", "document.invalid_references", "document.schema_violation"} <= values
    counts = {}
    for c in ErrorCode:
        counts[SEVERITY[c]] = counts.get(SEVERITY[c], 0) + 1
    assert counts == {"service": 2, "usage": 13, "server": 2}


def test_parent_chain_is_total():
    root = ErrorCode.INTERNAL_UNEXPECTED
    assert root not in PARENT
    for code in ErrorCode:
        c = chain(code)
        assert len(c) == len(set(c)), f"cycle in chain of {code}"
        assert c[0] is code and c[-1] is root
        assert severity(code) in {"service", "usage", "server"}
    assert set(PARENT) | {root} == set(ErrorCode)


# ---- Step 2: classifier witnesses (synthetic driver exceptions) -------------

import pytest
from arango import exceptions as ax
from arango.request import Request
from arango.response import Response

from mcp_arangodb_async.errors import ToolFailure, classify_exception

E = ErrorCode


def server_exc(cls, error_code=None, http_code=400):
    """Build a driver exception from its own classes (no live server)."""
    resp = Response("get", "http://x/_api/y", {}, http_code, "status", "")
    resp.error_code = error_code
    resp.error_message = "synthetic"
    req = Request(method="get", endpoint="/_api/y")
    return cls(resp, req)


WITNESSES = [
    # (id, exception factory, expected code)
    ("conn-aborted", lambda: ConnectionAbortedError("Can't connect to host(s) within limit (3)"), E.DB_UNAVAILABLE),
    ("http-503", lambda: server_exc(ax.CollectionListError, None, 503), E.DB_UNAVAILABLE),
    ("http-504", lambda: server_exc(ax.CollectionListError, None, 504), E.DB_UNAVAILABLE),
    ("err-18", lambda: server_exc(ax.AQLQueryExecuteError, 18, 500), E.DB_UNAVAILABLE),
    ("err-30", lambda: server_exc(ax.AQLQueryExecuteError, 30, 500), E.DB_UNAVAILABLE),
    ("err-1457", lambda: server_exc(ax.AQLQueryExecuteError, 1457, 500), E.DB_UNAVAILABLE),
    ("err-1478", lambda: server_exc(ax.AQLQueryExecuteError, 1478, 500), E.DB_UNAVAILABLE),
    ("err-1521", lambda: server_exc(ax.AQLQueryExecuteError, 1521, 500), E.DB_UNAVAILABLE),
    ("http-500-unmapped", lambda: server_exc(ax.CollectionListError, None, 500), E.DB_UNAVAILABLE),
    ("server-connection-error", lambda: server_exc(ax.ServerConnectionError, None, 502), E.DB_ACCESS_DENIED),
    ("jwt-auth-error", lambda: server_exc(ax.JWTAuthError, None, 401), E.DB_ACCESS_DENIED),
    ("http-401", lambda: server_exc(ax.CollectionListError, None, 401), E.DB_ACCESS_DENIED),
    ("http-403", lambda: server_exc(ax.CollectionListError, None, 403), E.DB_ACCESS_DENIED),
    ("err-11", lambda: server_exc(ax.CollectionListError, 11, 403), E.DB_ACCESS_DENIED),
    ("jwt-expired", lambda: ax.JWTExpiredError("expired"), E.DB_ACCESS_DENIED),
    ("err-1228", lambda: server_exc(ax.DatabaseListError, 1228, 404), E.DB_TARGET_INVALID),
    ("err-1229", lambda: server_exc(ax.DatabaseListError, 1229, 400), E.DB_TARGET_INVALID),
    ("err-1203", lambda: server_exc(ax.CollectionPropertiesError, 1203, 404), E.COLLECTION_NOT_FOUND),
    ("err-1207", lambda: server_exc(ax.CollectionCreateError, 1207, 409), E.RESOURCE_ALREADY_EXISTS),
    ("err-1925", lambda: server_exc(ax.GraphCreateError, 1925, 409), E.RESOURCE_ALREADY_EXISTS),
    ("err-1202", lambda: server_exc(ax.DocumentGetError, 1202, 404), E.DOCUMENT_NOT_FOUND),
    ("err-1200", lambda: server_exc(ax.DocumentUpdateError, 1200, 412), E.DOCUMENT_CONFLICT),
    ("err-1210", lambda: server_exc(ax.DocumentInsertError, 1210, 409), E.DOCUMENT_CONFLICT),
    *[
        (f"aql-{n}", (lambda n=n: server_exc(ax.AQLQueryExecuteError, n, 400)), E.AQL_INVALID)
        for n in (1501, 1504, 1512, 1540, 1541, 1551, 1552, 1553, 1563, 1578)
    ],
    ("err-1924", lambda: server_exc(ax.GraphPropertiesError, 1924, 404), E.GRAPH_NOT_FOUND),
    ("err-1926", lambda: server_exc(ax.GraphPropertiesError, 1926, 404), E.GRAPH_MEMBER_MISSING),
    ("err-1939", lambda: server_exc(ax.GraphPropertiesError, 1939, 400), E.GRAPH_MEMBER_MISSING),
    ("err-1212", lambda: server_exc(ax.IndexDeleteError, 1212, 404), E.INDEX_NOT_FOUND),
    ("other-4xx", lambda: server_exc(ax.CollectionListError, None, 418), E.DB_OPERATION_FAILED),
    ("other-err", lambda: server_exc(ax.CollectionListError, 9999, 400), E.DB_OPERATION_FAILED),
    ("typed-schema", lambda: ToolFailure(E.SCHEMA_NOT_FOUND, "Stored schema not found: c:s"), E.SCHEMA_NOT_FOUND),
    ("typed-graph", lambda: ToolFailure(E.GRAPH_NOT_FOUND, "Graph 'g' does not exist"), E.GRAPH_NOT_FOUND),
    ("keyerror", lambda: KeyError("collection"), E.INTERNAL_UNEXPECTED),
    ("value-error", lambda: ValueError("bad arg"), E.INTERNAL_UNEXPECTED),
    ("os-error", lambda: OSError("disk"), E.INTERNAL_UNEXPECTED),
    ("client-error", lambda: ax.CursorStateError("closed"), E.INTERNAL_UNEXPECTED),
    ("runtime", lambda: RuntimeError("boom"), E.INTERNAL_UNEXPECTED),
]


@pytest.mark.parametrize("make,expected", [(w[1], w[2]) for w in WITNESSES], ids=[w[0] for w in WITNESSES])
def test_classifier_witnesses(make, expected):
    assert classify_exception(make()) is expected


def test_classifier_connect_phase_falls_to_unavailable():
    assert classify_exception(RuntimeError("x"), phase="connect") is E.DB_UNAVAILABLE
    # a classifiable exception keeps its own code in the connect phase
    assert classify_exception(server_exc(ax.JWTAuthError, None, 401), phase="connect") is E.DB_ACCESS_DENIED


# ---- Step 3: attach points --------------------------------------------------

import json
from unittest.mock import MagicMock, patch

from mcp_arangodb_async import entry
from mcp_arangodb_async.entry import server
from mcp_arangodb_async.error_handling import handle_errors
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

CODE_KEYS = {"code", "severity", "code_chain"}


def test_point_a_handle_exception_adds_fields_only():
    @handle_errors
    def boom(db, args):
        raise server_exc(ax.CollectionPropertiesError, 1203, 404)

    out = boom(MagicMock(), {})
    assert out["type"] == "ArangoError"
    assert out["error"].startswith("Database operation failed: ")
    assert out["code"] == "collection.not_found"
    assert out["severity"] == "usage"
    assert out["code_chain"] == ["collection.not_found", "db.operation_failed", "internal.unexpected"]

    @handle_errors
    def other(db, args):
        raise RuntimeError("x")

    out = other(MagicMock(), {})
    assert (out["error"], out["type"]) == ("Operation failed: x", "RuntimeError")
    assert out["code"] == "internal.unexpected"

    @handle_errors
    def keyerr(db, args):
        raise KeyError("q")

    out = keyerr(MagicMock(), {})
    assert out["type"] == "KeyError" and out["code"] == "internal.unexpected"


async def _call(name, args, lifespan):
    with patch.object(server, "request_context") as ctx:
        ctx.lifespan_context = lifespan
        res = await server._handlers["call_tool"](name, args)
    assert len(res) == 1
    return json.loads(res[0].text)


@pytest.mark.asyncio
async def test_point_b_safety_net_on_unserializable_result():
    """Reachable for a registered handler: the result is serialised inside the try."""
    out = await _call(
        "arango_list_collections", {}, {"db": MagicMock(), "client": MagicMock()}
    )
    assert CODE_KEYS <= set(out) or "error" not in out  # baseline: real handler path
    reg = TOOL_REGISTRY["arango_list_collections"]
    with patch.object(reg, "handler", lambda db, args: {"x": object()}, create=False):
        out = await _call("arango_list_collections", {}, {"db": MagicMock(), "client": MagicMock()})
    assert out["tool"] == "arango_list_collections"
    assert "not JSON serializable" in out["error"]
    assert out["code"] == "internal.unexpected"
    assert out["code_chain"] == ["internal.unexpected"]


@pytest.mark.asyncio
async def test_point_b_prime_protocol_returns():
    # unknown tool: no code (Q-014)
    out = await _call("no_such_tool", {}, {})
    assert out == {"error": "Unknown tool: no_such_tool"}

    # validation failure: argument class, no code
    out = await _call("arango_query", {}, {"db": MagicMock()})
    assert out["error"] == "ValidationError" and "code" not in out

    # lazy connect failure with no multi-db components -> server.component_unavailable (Q-017)
    out = await _call("arango_list_collections", {}, {})
    assert out["error"] == "Database unavailable"
    assert out["code"] == "server.component_unavailable" and out["severity"] == "server"

    # db not configured
    mgr = MagicMock()

    async def _raise_key(_k):
        raise KeyError("nope")

    mgr.get_connection = _raise_key
    mgr.get_configured_databases.return_value = {"a": 1}
    ss = MagicMock()
    ss.has_session.return_value = True
    with patch.object(entry, "resolve_database", return_value="nope"):
        out = await _call(
            "arango_list_collections", {}, {"session_state": ss, "db_manager": mgr, "config_loader": MagicMock()}
        )
    assert out["error"] == "Target database not configured."
    assert out["code"] == "db.target_invalid"

    # connection failure (auth) classified from the exception
    async def _raise_auth(_k):
        raise server_exc(ax.JWTAuthError, None, 401)

    mgr.get_connection = _raise_auth
    with patch.object(entry, "resolve_database", return_value="x"):
        out = await _call(
            "arango_list_collections", {}, {"session_state": ss, "db_manager": mgr, "config_loader": MagicMock()}
        )
    assert out["error"] == "Failed to get database connection"
    assert out["code"] == "db.access_denied"


# ---- Step 4: inline sites, typed raises, T10 guard, parity ------------------

import ast
from pathlib import Path

PKG = Path(entry.__file__).parent

# Dicts with an "error" key that intentionally carry no code, allowlisted by
# (file, enclosing function, error literal). Per-item batch records are appended
# to lists, never returned, so the guard does not see them (hardening leaf).
T10_ALLOWLIST = {
    # Q-014: unknown tool is the SDK's concern; no code.
    ("entry.py", "_dispatch_tool", "Unknown tool"),
    # argument class (MCP input validation stays on); no code.
    ("entry.py", "_dispatch_tool", "ValidationError"),
}


def _is_spread_failure_fields(k, v):
    return k is None and isinstance(v, ast.Call) and getattr(v.func, "id", None) in {"failure_fields", "_failure_of"}


def _uncoded_error_dicts(path: Path):
    """Every returned dict (or dict passed to _json_content) with an "error" key and no code."""
    tree = ast.parse(path.read_text())
    found = []

    def check(d, fn, lineno):
        keys = [k.value if isinstance(k, ast.Constant) else None for k in d.keys]
        if "error" not in keys or "code" in keys:
            return
        if any(_is_spread_failure_fields(k, v) for k, v in zip(d.keys, d.values)):
            return
        err = d.values[keys.index("error")]
        lit = err.value if isinstance(err, ast.Constant) else (
            err.values[0].value if isinstance(err, ast.JoinedStr) and err.values
            and isinstance(err.values[0], ast.Constant) else "<dynamic>"
        )
        lit = lit.split(":")[0]
        found.append((path.name, fn, lit.strip(), lineno))

    class V(ast.NodeVisitor):
        def __init__(self):
            self.fn = []

        def visit_FunctionDef(self, node):
            self.fn.append(node.name)
            self.generic_visit(node)
            self.fn.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_Return(self, node):
            if isinstance(node.value, ast.Dict):
                check(node.value, self.fn[-1] if self.fn else "", node.lineno)
            self.generic_visit(node)

        def visit_Call(self, node):
            if getattr(node.func, "id", None) == "_json_content" and node.args \
                    and isinstance(node.args[0], ast.Dict):
                check(node.args[0], self.fn[-1] if self.fn else "", node.lineno)
            self.generic_visit(node)

    V().visit(tree)
    return found


def _unallowed(path):
    return [m for m in _uncoded_error_dicts(path) if m[:3] not in T10_ALLOWLIST]


def test_error_dicts_carry_code():
    missing = []
    for fname in ("handlers.py", "graph_backup.py", "entry.py"):
        missing += _unallowed(PKG / fname)
    assert not missing, f"error dicts without code: {missing}"
    # the allowlist is exactly what entry.py leaves uncoded (no stale entries)
    used = {m[:3] for m in _uncoded_error_dicts(PKG / "entry.py")}
    assert used == T10_ALLOWLIST


def test_error_dict_guard_detects_missing_code(tmp_path):
    f = tmp_path / "x.py"
    f.write_text("def h():\n    return {'error': 'x'}\n")
    assert _uncoded_error_dicts(f) == [("x.py", "h", "x", 2)]


def test_typed_raises_are_value_errors_with_codes():
    from mcp_arangodb_async import handlers
    from mcp_arangodb_async.graph_backup import backup_graph_to_dir

    db = MagicMock()
    db.has_graph.return_value = False
    with pytest.raises(ValueError, match="Graph 'g' does not exist") as ei:
        backup_graph_to_dir(db, "g")
    assert isinstance(ei.value, ToolFailure) and ei.value.code is E.GRAPH_NOT_FOUND

    db = MagicMock()
    db.collection.return_value.indexes.return_value = []
    out = handlers.handle_delete_index(db, {"collection": "c", "id_or_name": "nm"})
    assert out["code"] == "index.not_found"
    assert out["error"] == "Operation failed: Index with name 'nm' not found in collection 'c'"
    assert out["type"] == "ValueError"  # wire type unchanged by ToolFailure


def test_inline_collection_missing_carries_code():
    from mcp_arangodb_async import handlers

    db = MagicMock()
    db.has_collection.return_value = False
    out = handlers.handle_insert(db, {"collection": "c", "document": {}})
    assert out["type"] == "CollectionNotFound"
    assert out["code"] == "collection.not_found"
    assert out["code_chain"][-1] == "internal.unexpected"


@pytest.mark.asyncio
async def test_parity_code_severity():
    """The same driver exception through two different tools gives identical code and severity."""
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    seen = []
    for tool, args, arm in (
        ("arango_query", {"query": "RETURN 1"}, lambda db: setattr(db.aql.execute, "side_effect", exc)),
        ("arango_list_collections", {}, lambda db: setattr(db, "collections", MagicMock(side_effect=exc))),
    ):
        db = MagicMock()
        arm(db)
        out = await _call(tool, args, {"db": db, "client": MagicMock()})
        seen.append((out["code"], out["severity"], out["code_chain"]))
    assert seen[0] == seen[1] == (
        "collection.not_found", "usage",
        ["collection.not_found", "db.operation_failed", "internal.unexpected"],
    )


# ---- Step 5: additive guard (T12) -------------------------------------------

@pytest.mark.asyncio
async def test_failure_response_is_additive():
    """Snapshot of an assembled usage failure: legacy keys byte-identical, additive keys only, one block."""
    exc = server_exc(ax.CollectionPropertiesError, 1203, 404)
    db = MagicMock()
    db.aql.execute.side_effect = exc
    with patch.object(server, "request_context") as ctx:
        ctx.lifespan_context = {"db": db, "client": MagicMock()}
        res = await server._handlers["call_tool"]("arango_query", {"query": "RETURN 1"})

    assert len(res) == 1  # no second content block
    data = json.loads(res[0].text)
    legacy = {"error": f"Database operation failed: {exc}", "type": "ArangoError"}
    assert {k: data[k] for k in legacy} == legacy
    assert list(data) == ["error", "type", "code", "severity", "code_chain", "recovery"]
    assert data["code"] == "collection.not_found"
    assert data["severity"] == "usage"
    assert data["code_chain"] == [
        "collection.not_found", "db.operation_failed", "internal.unexpected"
    ]
    # the serialised legacy prefix is untouched
    assert res[0].text.startswith(json.dumps(legacy, ensure_ascii=False)[:-1])
