"""Per-item errors swallowed inside successful batch responses carry a failure code.

A service-severity item failure also sets a top-level ``severity`` so the loud
mechanism (alert key, error-level log notification) from ``louder_failures`` fires.
"""

import json
from unittest.mock import MagicMock

import pytest

from mcp_arangodb_async import handlers
from mcp_arangodb_async.errors import ErrorCode, ToolFailure
from mcp_arangodb_async.recovery.finalize import finalize, is_service_failure

SERVICE = ToolFailure(ErrorCode.DB_UNAVAILABLE, "down")
USAGE = ToolFailure(ErrorCode.COLLECTION_NOT_FOUND, "missing")


def _db(**side_effects):
    db = MagicMock()
    for method, exc in side_effects.items():
        getattr(db.collection.return_value, method).side_effect = exc
    return db


def _bulk_insert(db, n=3, **extra):
    return handlers.handle_bulk_insert(
        db, {"collection": "c", "documents": [{"a": i} for i in range(n)], "batch_size": 1, **extra}
    )


def _bulk_update(db, n=3, **extra):
    return handlers.handle_bulk_update(
        db, {"collection": "c", "updates": [{"key": str(i), "update": {"a": i}} for i in range(n)], "batch_size": 1, **extra}
    )


@pytest.mark.parametrize("call,method", [(_bulk_insert, "insert_many"), (_bulk_update, "update_many")])
def test_bulk_item_errors_coded(call, method):
    out = call(_db(**{method: SERVICE}), on_error="continue")
    assert out["error_count"] == 3 and len(out["errors"]) == 3
    assert {e["code"] for e in out["errors"]} == {"db.unavailable"}
    assert out["errors"][0]["batch_start"] == 0 and "error" in out["errors"][0]  # keys kept
    assert out["severity"] == "service"
    loud = finalize(out, "arango_bulk_insert")
    assert list(loud)[0] == "alert" and is_service_failure(loud)


@pytest.mark.parametrize("call,method", [(_bulk_insert, "insert_many"), (_bulk_update, "update_many")])
def test_bulk_usage_item_errors_have_code_but_no_severity(call, method):
    out = call(_db(**{method: USAGE}), on_error="continue")
    assert {e["code"] for e in out["errors"]} == {"collection.not_found"}
    assert "severity" not in out and "alert" not in finalize(out, "arango_bulk_insert")


def test_bulk_success_keys_unchanged():
    db = MagicMock()
    db.collection.return_value.insert_many.return_value = [{"_id": "c/1"}]
    out = _bulk_insert(db, n=1)
    assert set(out) == {"total_documents", "inserted_count", "error_count", "errors", "inserted_ids", "success_rate"}
    assert "severity" not in out


def test_bulk_mixed_batches_flag_service_when_any_item_is_service():
    db = MagicMock()
    db.collection.return_value.insert_many.side_effect = [USAGE, SERVICE]
    out = _bulk_insert(db, n=2, on_error="continue")
    assert [e["code"] for e in out["errors"]] == ["collection.not_found", "db.unavailable"]
    assert out["severity"] == "service" and out["inserted_count"] == 0


@pytest.mark.asyncio
async def test_service_item_failure_fires_alert_and_one_log_notification():
    """The louder_failures mechanism fires for a service item failure in a successful response."""
    import json
    from unittest.mock import AsyncMock, patch

    from mcp_arangodb_async.entry import server

    session = MagicMock()
    session.send_log_message = AsyncMock()
    with patch.object(server, "request_context") as ctx:
        ctx.lifespan_context = {"db": _db(insert_many=SERVICE), "client": MagicMock()}
        ctx.session = session
        res = await server._handlers["call_tool"](
            "arango_bulk_insert", {"collection": "c", "documents": [{"a": 1}], "on_error": "continue"}
        )
    out = json.loads(res[0].text)
    assert len(res) == 1 and list(out)[0] == "alert" and out["severity"] == "service"
    assert out["errors"][0]["code"] == "db.unavailable"
    assert session.send_log_message.await_count == 1
    assert session.send_log_message.await_args.kwargs["level"] == "error"


# ---- backup and graph restore -------------------------------------------------


def _backup_db(cursor_exc):
    db = MagicMock()
    db.collections.return_value = [{"name": "a", "isSystem": False}, {"name": "b", "isSystem": False}]
    db.collection.return_value.all.side_effect = cursor_exc
    return db


def test_backup_item_errors_coded(tmp_path):
    from mcp_arangodb_async.backup import backup_collections_to_dir

    out = backup_collections_to_dir(_backup_db(SERVICE), str(tmp_path), collections=["a", "b"])
    assert [w["code"] for w in out["written"]] == ["db.unavailable"] * 2
    assert {"output_dir", "written", "total_collections", "total_documents"} <= set(out)
    assert out["severity"] == "service"
    assert list(finalize(out, "arango_backup"))[0] == "alert"

    out = backup_collections_to_dir(_backup_db(USAGE), str(tmp_path), collections=["a"])
    assert out["written"][0]["code"] == "collection.not_found" and "severity" not in out


def _graph_dir(tmp_path):
    (tmp_path / "vertices").mkdir()
    (tmp_path / "edges").mkdir()
    (tmp_path / "vertices" / "v.json").write_text(json.dumps([{"_key": "1"}]))
    (tmp_path / "edges" / "e.json").write_text(json.dumps([{"_key": "1", "_from": "v/1", "_to": "v/1"}]))
    (tmp_path / "graph_metadata.json").write_text(
        json.dumps({"graph_name": "g", "graph_properties": {"edge_definitions": [], "orphan_collections": []}})
    )
    return str(tmp_path)


def _restore(db, tmp_path, **kw):
    from mcp_arangodb_async.graph_backup import restore_graph_from_dir

    return restore_graph_from_dir(db, _graph_dir(tmp_path), conflict_resolution="skip", **kw)


def test_restore_item_errors_coded(tmp_path):
    db = MagicMock()
    db.has_collection.return_value = True
    db.has_graph.return_value = False
    db.create_graph.side_effect = SERVICE
    out = _restore(db, tmp_path)
    graph_err = [e for e in out["errors"] if e["type"] == "graph"]
    assert graph_err and graph_err[0]["code"] == "db.unavailable"
    assert out["severity"] == "service" and out["graph_created"] is False
    assert {"graph_name", "restored_vertices", "restored_edges", "conflicts", "errors", "total_documents_restored"} <= set(out)


def test_restore_per_document_service_failure_sets_severity(tmp_path):
    db = MagicMock()
    db.has_collection.return_value = True
    db.has_graph.return_value = False
    db.collection.return_value.has.side_effect = SERVICE  # skip mode checks has() per document
    out = _restore(db, tmp_path)
    assert all(r["errors"] == 1 for r in out["restored_vertices"] + out["restored_edges"])
    assert all(r["error_codes"] == ["db.unavailable"] for r in out["restored_vertices"] + out["restored_edges"])
    assert out["severity"] == "service"
    assert list(finalize(out, "arango_restore_graph"))[0] == "alert"


def test_restore_usage_item_failure_has_no_severity(tmp_path):
    db = MagicMock()
    db.has_collection.return_value = True
    db.has_graph.return_value = False
    db.create_graph.side_effect = USAGE
    out = _restore(db, tmp_path)
    assert out["errors"][-1]["code"] == "collection.not_found" and "severity" not in out


def test_restore_per_file_error_codes_are_per_document_and_additive(tmp_path):
    """Q-019 (b): `errors` stays an int; `error_codes` has one code per failed document."""
    db = MagicMock()
    db.has_collection.return_value = True
    db.has_graph.return_value = False
    db.collection.return_value.has.side_effect = [SERVICE, USAGE, SERVICE]  # 3 docs, 3 failures
    graph_dir = _graph_dir(tmp_path)
    (tmp_path / "vertices" / "v.json").write_text(json.dumps([{"_key": "1"}, {"_key": "2"}, {"_key": "3"}]))
    (tmp_path / "edges" / "e.json").write_text(json.dumps([]))
    from mcp_arangodb_async.graph_backup import restore_graph_from_dir

    out = restore_graph_from_dir(db, graph_dir, conflict_resolution="skip")
    (v,) = out["restored_vertices"]
    assert v["errors"] == 3 and isinstance(v["errors"], int)
    assert v["error_codes"] == ["db.unavailable", "collection.not_found", "db.unavailable"]
    assert len(v["error_codes"]) == v["errors"]
    (e,) = out["restored_edges"]
    assert e["errors"] == 0 and e["error_codes"] == []
    assert out["severity"] == "service"  # unchanged by the new key
    assert {"collection", "inserted", "updated", "skipped", "errors", "total_processed"} <= set(v)


def test_restore_error_codes_do_not_enter_the_recovery_payload(tmp_path):
    """The 1200-char cap bounds the `recovery` block; error_codes live in the tool result."""
    db = MagicMock()
    db.has_collection.return_value = True
    db.has_graph.return_value = False
    db.collection.return_value.has.side_effect = SERVICE
    out = finalize(_restore(db, tmp_path), "arango_restore_graph")
    assert "recovery" not in json.dumps(out["restored_vertices"])
    if "recovery" in out:
        from mcp_arangodb_async.recovery.store import MAX_PAYLOAD_CHARS

        assert len(json.dumps(out["recovery"])) <= MAX_PAYLOAD_CHARS
