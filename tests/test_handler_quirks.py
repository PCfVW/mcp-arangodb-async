"""Probes pinning CURRENT handler behaviour (tools-refactor cycle 7).

Every test here is a probe: it records what the handler does today, not what
it should do. A failing probe means behaviour changed; decide deliberately
whether to update the probe. None of these tests endorses the behaviour.
Report: __reports__/tools-refactor/07-handler_quirks_confirmation_v0.md
"""

from unittest.mock import MagicMock

from mcp_arangodb_async.handlers import (
    handle_bulk_insert,
    handle_create_collection,
    handle_create_graph,
    handle_create_schema,
    handle_query_profile,
    handle_validate_document,
    handle_validate_references,
)
from mcp_arangodb_async.models import BulkInsertArgs, ValidateReferencesArgs
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY


def _db():
    return MagicMock(name="db")


# --- Quirk 1: arango_bulk_insert ignores validate_refs -----------------------

def test_bulk_insert_validate_refs_is_ignored():
    """PROBE of CURRENT behaviour (not an endorsement): validate_refs=True runs
    no reference check; no AQL is executed and bad refs are inserted."""
    db = _db()
    col = db.collection.return_value
    col.insert_many.return_value = [{"_id": "c/1"}, {"_id": "c/2"}]
    docs = [{"owner": "users/does-not-exist"}, {"owner": "nope/nope"}]
    res = handle_bulk_insert(
        db, {"collection": "c", "documents": docs, "validate_refs": True}
    )
    assert res["inserted_count"] == 2 and res["error_count"] == 0
    col.insert_many.assert_called_once()
    db.aql.execute.assert_not_called()
    db.has_document.assert_not_called()


def test_bulk_insert_validate_refs_is_disclosed_as_noop_in_schema():
    """Q-016 disclosure: validate_refs stays in the inputSchema as a boolean
    and its description says it is currently a no-op (behaviour unchanged)."""
    prop = BulkInsertArgs.model_json_schema()["properties"]["validate_refs"]
    assert prop["type"] == "boolean"
    assert "no-op" in prop["description"].lower()


# --- Quirk 2: validate_references fix_invalid deletes documents --------------

def test_validate_references_fix_invalid_deletes_documents():
    """PROBE of CURRENT behaviour (not an endorsement): fix_invalid=True
    deletes whole documents that hold an invalid reference."""
    db = _db()
    col = db.collection.return_value
    col.count.return_value = 3
    db.aql.execute.return_value = iter(
        [{"_id": "c/a", "_key": "a", "invalid_references": []},
         {"_id": "c/b", "_key": "b", "invalid_references": []}]
    )
    res = handle_validate_references(
        db, {"collection": "c", "reference_fields": ["r"], "fix_invalid": True}
    )
    col.delete_many.assert_called_once_with(["a", "b"])
    assert res["removed_count"] == 2


def test_validate_references_default_does_not_delete():
    """PROBE of CURRENT behaviour: without fix_invalid nothing is deleted."""
    db = _db()
    col = db.collection.return_value
    db.aql.execute.return_value = iter([{"_id": "c/a", "_key": "a"}])
    res = handle_validate_references(
        db, {"collection": "c", "reference_fields": ["r"]}
    )
    col.delete_many.assert_not_called()
    assert "removed_count" not in res and res["invalid_count"] == 1


def test_validate_references_fix_invalid_swallows_delete_failure():
    """PROBE of CURRENT behaviour (not an endorsement): a failing delete_many
    is swallowed and reported as removed_count 0, with no error field."""
    db = _db()
    col = db.collection.return_value
    db.aql.execute.return_value = iter([{"_id": "c/a", "_key": "a"}])
    col.delete_many.side_effect = RuntimeError("boom")
    res = handle_validate_references(
        db, {"collection": "c", "reference_fields": ["r"], "fix_invalid": True}
    )
    assert res["removed_count"] == 0 and "error" not in res


def test_validate_references_fix_invalid_description_discloses_deletion():
    """Q-016 disclosure: both the tool description and the fix_invalid field
    say it deletes documents (behaviour unchanged)."""
    prop = ValidateReferencesArgs.model_json_schema()["properties"]["fix_invalid"]
    assert "delete" in prop["description"].lower()
    desc = TOOL_REGISTRY["arango_validate_references"].description.lower()
    assert "delete" in desc


# --- Quirk 3: query_profile only explains ------------------------------------

def test_query_profile_explains_and_never_executes():
    """PROBE of CURRENT behaviour (not an endorsement): the handler calls
    aql.explain and never aql.execute; there are no runtime stats."""
    db = _db()
    db.aql.explain.return_value = {"plans": [{"p": 1}], "warnings": [], "stats": {"plansCreated": 1}}
    res = handle_query_profile(db, {"query": "FOR d IN c RETURN d"})
    db.aql.explain.assert_called_once()
    db.aql.execute.assert_not_called()
    assert set(res) == {"plans", "warnings", "stats"}


# --- Quirk 4: schemas only checked by validate_document ----------------------

def test_create_schema_stores_in_mcp_schemas_without_touching_target_collection():
    """PROBE of CURRENT behaviour: the schema lands in mcp_schemas under key
    '<collection>:<name>'; the target collection is never touched."""
    db = _db()
    db.has_collection.return_value = False
    col = db.collection.return_value
    col.has.return_value = False
    res = handle_create_schema(
        db, {"name": "s", "collection": "users", "schema": {"type": "object"}}
    )
    db.create_collection.assert_called_once_with("mcp_schemas", edge=False)
    db.collection.assert_called_once_with("mcp_schemas")
    assert res == {"created": True, "key": "users:s"}


def test_stored_schema_is_not_applied_on_insert():
    """PROBE of CURRENT behaviour (not an endorsement): the insert paths never
    read mcp_schemas, so a document violating a stored schema is accepted."""
    from mcp_arangodb_async.handlers import handle_insert

    db = _db()
    db.has_collection.return_value = True
    col = db.collection.return_value
    col.insert.return_value = {"_id": "users/1", "_key": "1", "_rev": "r"}
    handle_insert(db, {"collection": "users", "document": {"age": "not-an-int"}})
    col.insert.assert_called_once()
    assert all(c.args != ("mcp_schemas",) for c in db.collection.call_args_list)

    col.insert_many.return_value = [{"_id": "users/2"}]
    handle_bulk_insert(db, {"collection": "users", "documents": [{"age": "x"}]})
    assert all(c.args != ("mcp_schemas",) for c in db.collection.call_args_list)


def test_validate_document_applies_stored_schema():
    """PROBE of CURRENT behaviour: arango_validate_document is the only reader
    of a stored schema."""
    db = _db()
    db.has_collection.return_value = True
    db.collection.return_value.get.return_value = {
        "schema": {"type": "object", "properties": {"age": {"type": "integer"}}}
    }
    bad = handle_validate_document(
        db, {"collection": "users", "document": {"age": "x"}, "schema_name": "s"}
    )
    assert bad["valid"] is False
    db.collection.assert_called_with("mcp_schemas")


# --- Quirk 5: create_collection / create_graph are get-or-create ------------

def test_create_collection_returns_existing_without_error():
    """PROBE of CURRENT behaviour (not an endorsement): an existing collection
    is returned, even when the requested type differs, with no signal that
    nothing was created."""
    db = _db()
    db.has_collection.return_value = True
    db.collection.return_value.properties.return_value = {
        "name": "c", "type": 2, "waitForSync": False
    }
    res = handle_create_collection(db, {"name": "c", "type": "edge"})
    db.create_collection.assert_not_called()
    assert res["type"] == "document"  # requested edge, silently got document
    assert "created" not in res and "error" not in res


def test_create_graph_returns_requested_definitions_when_graph_exists():
    """PROBE of CURRENT behaviour (not an endorsement): for an existing graph
    nothing is created and the reply echoes the REQUESTED edge definitions,
    not the stored ones."""
    db = _db()
    db.has_collection.return_value = True
    db.has_graph.return_value = True
    eds = [{"edge_collection": "e", "from_collections": ["a"], "to_collections": ["b"]}]
    res = handle_create_graph(db, {"name": "g", "edge_definitions": eds})
    db.create_graph.assert_not_called()
    db.graph.assert_called_once_with("g")
    assert res["edge_definitions"] == eds
    assert "created" not in res and "error" not in res
