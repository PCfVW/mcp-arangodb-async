"""Output consistency (Q-019/Q-020): same semantic nature, same key, additively.

Every test also asserts the pre-existing keys are untouched (no rename, no type change).
"""

import json
from unittest.mock import MagicMock

import pytest

from mcp_arangodb_async import handlers
from mcp_arangodb_async.errors import ErrorCode, ToolFailure, coded_item, item_fields, severity
from mcp_arangodb_async.recovery.resolve import resolve
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

SERVICE = ToolFailure(ErrorCode.DB_UNAVAILABLE, "down")
USAGE = ToolFailure(ErrorCode.COLLECTION_NOT_FOUND, "missing")


# ---- Step 1: helper ---------------------------------------------------------


def test_item_fields_code_and_severity():
    assert item_fields(SERVICE) == {"code": "db.unavailable", "severity": "service"}
    assert item_fields(USAGE) == {"code": "collection.not_found", "severity": "usage"}
    assert item_fields(RuntimeError("x")) == {"code": "internal.unexpected", "severity": "server"}
    assert item_fields(RuntimeError("x"), "connect")["code"] == "db.unavailable"
    assert coded_item(ErrorCode.GRAPH_NOT_FOUND) == {"code": "graph.not_found", "severity": "usage"}


# ---- Step 2: validation tools (gaps 1, 3, 7, 10a) ---------------------------


def test_validate_references_problem_code_matches_insert_with_validation():
    db = MagicMock()
    db.collection.return_value.count.return_value = 2
    db.aql.execute.return_value = iter([{"_id": "c/a", "_key": "a", "invalid_references": [{"field": "r", "value": "x/1"}]}])
    out = handlers.handle_validate_references(db, {"collection": "c", "reference_fields": ["r"]})

    db2 = MagicMock()
    db2.aql.execute.return_value = iter([[{"field": "r", "value": "x/1"}]])
    ins = handlers.handle_insert_with_validation(db2, {"collection": "c", "document": {"r": "x/1"}, "reference_fields": ["r"]})

    (item,) = out["invalid_documents"]
    assert item["code"] == ins["code"] == "document.invalid_references"
    assert item["severity"] == ins["severity"] and item["error"] == ins["error"]
    assert item["_key"] == "a" and item["invalid_references"]  # old keys kept
    assert out["invalid_count"] == 1 and out["validation_passed"] is False  # old keys kept
    assert out["valid"] is False and out["error_count"] == 1 and out["truncated"] is False


def test_validate_references_truncation_is_flagged_with_total():
    db = MagicMock()
    db.collection.return_value.count.return_value = 150
    db.aql.execute.return_value = iter([{"_id": f"c/{i}", "_key": str(i)} for i in range(130)])
    out = handlers.handle_validate_references(db, {"collection": "c", "reference_fields": ["r"]})
    assert len(out["invalid_documents"]) == 100 == out["returned_count"]
    assert out["invalid_count"] == out["error_count"] == 130 and out["truncated"] is True


def test_validate_references_clean_run_shape():
    db = MagicMock()
    db.aql.execute.return_value = iter([])
    out = handlers.handle_validate_references(db, {"collection": "c", "reference_fields": ["r"]})
    assert out["valid"] is True and out["error_count"] == 0 and out["truncated"] is False
    assert out["invalid_documents"] == [] and out["validation_passed"] is True


def test_validate_document_problems_carry_code_error_and_count():
    out = handlers.handle_validate_document(
        MagicMock(),
        {"collection": "c", "document": {"a": "str"}, "schema": {"type": "object", "properties": {"a": {"type": "integer"}}}},
    )
    assert out["valid"] is False and out["error_count"] == len(out["errors"]) == 1
    (e,) = out["errors"]
    assert e["message"] == e["error"] and e["code"] == "document.schema_violation" and e["severity"] == "usage"
    assert set(e) >= {"message", "path", "validator"}  # old keys kept
    assert ErrorCode(e["code"]) is ErrorCode.DOCUMENT_SCHEMA_VIOLATION  # Q-022: a taxonomy member
    assert e["severity"] == severity(ErrorCode.DOCUMENT_SCHEMA_VIOLATION)
    ok = handlers.handle_validate_document(MagicMock(), {"collection": "c", "document": {"a": 1}, "schema": {"type": "object"}})
    assert ok == {"valid": True}  # clean result kept byte-identical (pinned by an existing test)


def test_schema_violation_code_resolves_to_recovery_with_registered_tools():
    code = ErrorCode.DOCUMENT_SCHEMA_VIOLATION
    out = resolve(code, "arango_validate_document")
    assert out is not None and [s["tool"] for s in out.steps] == ["arango_create_schema"]
    other = resolve(code, "arango_insert_with_validation")
    assert {s["tool"] for s in other.steps} == {"arango_create_schema", "arango_validate_document"}
    for step in (*out.steps, *other.steps):
        assert step["tool"] in TOOL_REGISTRY


def test_graph_integrity_problems_are_coded_and_counted():
    from mcp_arangodb_async.graph_backup import validate_graph_integrity

    db = MagicMock()
    db.has_graph.return_value = True
    db.has_collection.return_value = True
    db.graph.return_value.properties.return_value = {
        "edge_definitions": [
            {"edge_collection": "e1", "from_vertex_collections": ["v"], "to_vertex_collections": ["v"]},
            {"edge_collection": "e2", "from_vertex_collections": ["v"], "to_vertex_collections": ["v"]},
        ]
    }
    db.aql.execute.side_effect = [iter([{"_id": "e1/1", "_from": "v/1", "_to": "v/9", "from_exists": True, "to_exists": False}]), SERVICE]
    out = validate_graph_integrity(db, "g", return_details=True)
    (r,) = out["results"]
    (orphan,) = r["orphaned_edges"]
    assert orphan["code"] == "document.invalid_references" and orphan["_id"] == "e1/1"
    (q,) = r["constraint_violations"]
    assert q["code"] == "db.unavailable" and q["severity"] == "service" and q["type"] == "query_error" and "error" in q
    assert r["error_count"] == out["error_count"] == 2
    assert out["total_orphaned_edges"] == 1 and out["total_constraint_violations"] == 1  # old keys kept


# ---- Step 3: batch and backup results (gaps 2, 4, 5, 8, 10b) ----------------


def _bulk(method, handler, key, **extra):
    db = MagicMock()
    getattr(db.collection.return_value, method).side_effect = [USAGE, SERVICE]
    return handler(db, {"collection": "c", key: [{"_key": "1", "a": 1}, {"_key": "2", "a": 2}], "batch_size": 1, "on_error": "continue"})


@pytest.mark.parametrize(
    "method,handler,key",
    [("insert_many", handlers.handle_bulk_insert, "documents"), ("update_many", handlers.handle_bulk_update, "updates")],
)
def test_bulk_items_carry_severity_on_every_coded_item(method, handler, key):
    out = _bulk(method, handler, key)
    assert [e["code"] for e in out["errors"]] == ["collection.not_found", "db.unavailable"]
    assert [e["severity"] for e in out["errors"]] == ["usage", "service"]
    assert out["error_count"] == 2 and out["errors"][0]["batch_start"] == 0 and "error" in out["errors"][0]


def test_bulk_update_has_total_documents_and_success_rate_like_bulk_insert():
    db = MagicMock()
    db.collection.return_value.update_many.return_value = [{"_key": "1"}]
    out = handlers.handle_bulk_update(db, {"collection": "c", "updates": [{"key": "1", "update": {"a": 1}}]})
    assert out["total_documents"] == out["total_updates"] == 1 and out["success_rate"] == 1.0
    assert out["updated_count"] == 1 and out["error_count"] == 0  # old keys kept
    out = _bulk("update_many", handlers.handle_bulk_update, "updates")
    assert out["success_rate"] == 0.0 and out["total_documents"] == 2


def _backup_db(*excs):
    db = MagicMock()
    db.collections.return_value = [{"name": "a", "isSystem": False}, {"name": "b", "isSystem": False}]
    db.collection.return_value.all.side_effect = list(excs)
    return db


def test_backup_has_errors_list_error_count_and_successful_count(tmp_path):
    from mcp_arangodb_async.backup import backup_collections_to_dir

    db = _backup_db(iter([{"x": 1}]), USAGE)
    out = backup_collections_to_dir(db, str(tmp_path), collections=["a", "b"])
    assert out["total_collections"] == 2 and out["successful_collections"] == 1
    assert out["error_count"] == 1 == len(out["errors"])
    (e,) = out["errors"]
    assert e["collection"] == "b" and e["code"] == "collection.not_found" and e["severity"] == "usage" and "error" in e
    assert [w["collection"] for w in out["written"]] == ["a", "b"]  # written[] untouched
    assert out["written"][1]["code"] == "collection.not_found" and out["written"][1]["severity"] == "usage"
    assert out["written"][0] == {"collection": "a", "path": out["written"][0]["path"], "count": 1}


def test_backup_without_failures_has_empty_errors(tmp_path):
    from mcp_arangodb_async.backup import backup_collections_to_dir

    out = backup_collections_to_dir(_backup_db(iter([]), iter([])), str(tmp_path), collections=["a", "b"])
    assert out["errors"] == [] and out["error_count"] == 0 and out["successful_collections"] == 2
    assert "severity" not in out


def _restore_dir(tmp_path):
    (tmp_path / "vertices").mkdir()
    (tmp_path / "edges").mkdir()
    (tmp_path / "vertices" / "v.json").write_text(json.dumps([{"_key": "1"}, {"_key": "2"}]))
    (tmp_path / "graph_metadata.json").write_text(
        json.dumps({"graph_name": "g", "graph_properties": {"edge_definitions": [], "orphan_collections": []}})
    )
    return str(tmp_path)


def test_restore_error_count_everywhere_and_item_severity(tmp_path):
    from mcp_arangodb_async.graph_backup import restore_graph_from_dir

    db = MagicMock()
    db.has_collection.return_value = True
    db.has_graph.return_value = False
    db.collection.return_value.has.side_effect = USAGE  # both documents fail
    db.create_graph.side_effect = SERVICE
    out = restore_graph_from_dir(db, _restore_dir(tmp_path), conflict_resolution="skip")
    (v,) = out["restored_vertices"]
    assert v["errors"] == 2 and isinstance(v["errors"], int) and v["error_count"] == 2
    (g,) = out["errors"]
    assert g["code"] == "db.unavailable" and g["severity"] == "service" and g["type"] == "graph"
    assert out["error_count"] == 3  # 1 record + 2 failed documents
    assert isinstance(out["errors"], list)


# ---- Step 4: named-graph backup and database status (gaps 6, 9, 2) ----------


def test_backup_named_graphs_missing_graphs_are_coded_and_counted(tmp_path):
    from mcp_arangodb_async.graph_backup import backup_named_graphs

    db = MagicMock()
    db.graphs.return_value = [{"name": "g1", "edge_definitions": []}]
    out = backup_named_graphs(db, str(tmp_path / "g.json"), ["g1", "nope"])
    assert out["missing_graphs"] == ["nope"] and out["graphs_backed_up"] == 1  # old keys kept
    assert out["error_count"] == 1
    (e,) = out["errors"]
    assert e["graph"] == "nope" and e["code"] == "graph.not_found" and e["severity"] == "usage" and "error" in e
    clean = backup_named_graphs(db, str(tmp_path / "h.json"), ["g1"])
    assert clean["errors"] == [] and clean["error_count"] == 0


@pytest.mark.asyncio
async def test_database_status_per_database_error_is_coded_beside_raw_string():
    from types import SimpleNamespace

    cfg = lambda: SimpleNamespace(url="http://x", database="d", username="u")  # noqa: E731
    dm = MagicMock()
    dm.get_configured_databases.return_value = {"ok": cfg(), "bad": cfg(), "down": cfg()}

    async def conn(key):
        if key == "bad":
            raise RuntimeError("Connection timeout")  # unclassifiable -> db.unavailable on connect
        if key == "down":
            raise USAGE
        db = MagicMock()
        db.version.return_value = "3.11"
        return MagicMock(), db

    dm.get_connection = conn
    out = await handlers.handle_arango_database_status(
        MagicMock(), {"_session_context": {"db_manager": dm, "session_state": None, "session_id": "s"}}
    )
    by = {d["key"]: d for d in out["databases"]}
    assert "code" not in by["ok"] and by["ok"]["status"] == "connected"
    assert by["bad"]["error"] == "Connection timeout" and by["bad"]["status"] == "error"  # raw string kept
    assert (by["bad"]["code"], by["bad"]["severity"]) == ("db.unavailable", "service")
    assert (by["down"]["code"], by["down"]["severity"]) == ("collection.not_found", "usage")
    assert out["summary"]["failed"] == out["summary"]["error_count"] == 2  # old key kept
