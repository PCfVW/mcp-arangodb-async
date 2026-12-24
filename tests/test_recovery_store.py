"""Tests for the recovery store (strict schema, loader containment)."""

import logging
import tomllib
from pathlib import Path

import pytest

from mcp_arangodb_async.recovery import store as store_mod
from mcp_arangodb_async.recovery.store import load_store, parse_records

ROOT = Path(__file__).resolve().parent.parent

GOOD = """
- code: collection.not_found
  applies_to: [arango_insert]
  fix: "Collection does not exist."
  steps:
    - tool: arango_list_collections
      why: "Shows which collections exist."
"""


def test_pyyaml_declared():
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    assert "pyyaml>=6,<7" in [d.replace(" ", "").lower() for d in deps]


@pytest.mark.parametrize(
    "text, match",
    [
        (GOOD.replace("fix:", "unknown: 1\n  fix:"), r"unknown\s+Extra inputs are not permitted"),
        (GOOD.replace("collection.not_found", "no.such_code"), r"code\s+Input should be 'db\.unavailable'"),
        (GOOD + GOOD, r"duplicate record for collection\.not_found / arango_insert"),
        (
            GOOD.replace("steps:\n    - tool: arango_list_collections\n      why: \"Shows which collections exist.\"", "steps: []"),
            r"a record with no steps must set escalate: true",
        ),
        (GOOD.replace("why:", "extra: 1\n      why:"), r"steps\.0\.extra\s+Extra inputs are not permitted"),
        (GOOD.replace("why:", "args: {}\n      why:"), r"steps\.0\.args\s+Extra inputs are not permitted"),  # args rejected
        (GOOD.replace('      why: "Shows which collections exist."\n', ""), r"steps\.0\.why\s+Field required"),
        (GOOD.replace("Shows which collections exist.", ""), r"steps\.0\.why\s+String should have at least 1 character"),
        (GOOD.replace("Shows which collections exist.", "x" * 161), r"steps\.0\.why\s+String should have at most 160 characters"),
        (GOOD.replace('"Collection does not exist."', '"' + "x" * 281 + '"'), r"fix\s+String should have at most 280 characters"),
        ("version: 1\nrecords: []", r"recovery store must be a YAML list of records"),
    ],
)
def test_store_schema_strict(text, match):
    # each negative case must hit its own rule, not just any validation error
    with pytest.raises(ValueError, match=match):
        parse_records(text)


def test_store_schema_accepts_good_and_has_no_version_field():
    (rec,) = parse_records(GOOD)
    assert rec.code.value == "collection.not_found"
    assert "version" not in type(rec).model_fields


def test_store_logs_sha256(tmp_path, caplog):
    p = tmp_path / "r.yaml"
    p.write_text(GOOD)
    import hashlib

    with caplog.at_level(logging.INFO, logger=store_mod.logger.name):
        load_store(p)
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    lines = [r.getMessage() for r in caplog.records if digest in r.getMessage()]
    assert len(lines) == 1


def test_loader_contains_missing_and_malformed(tmp_path, caplog):
    with caplog.at_level(logging.ERROR, logger=store_mod.logger.name):
        assert load_store(tmp_path / "absent.yaml").records == []
        bad = tmp_path / "bad.yaml"
        bad.write_text("- code: [unterminated\n")
        assert load_store(bad).records == []
        invalid = tmp_path / "invalid.yaml"
        invalid.write_text(GOOD.replace("collection.not_found", "no.such_code"))
        assert load_store(invalid).records == []
    assert len(caplog.records) == 3


def test_shipped_store_parses_strictly():
    records = parse_records(store_mod.STORE_PATH.read_text())
    assert records
    assert load_store().records  # containment path not taken


# ---- Step 4: resolver and accuracy tests against the live registry ----------

import inspect
import json
import re

from mcp_arangodb_async import handlers  # noqa: F401  (populates TOOL_REGISTRY)
from mcp_arangodb_async.errors import PARENT, ErrorCode, chain
from mcp_arangodb_async.recovery.resolve import resolve
from mcp_arangodb_async.recovery.store import (
    MAX_FIX_CHARS,
    MAX_PAYLOAD_CHARS,
    MAX_STEPS,
    MAX_WHY_CHARS,
    SILENT,
    WILDCARD,
)
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

STORE = load_store()
TOOL_RE = re.compile(r"arango_[a-z_]+")


def _tools_for(rec):
    return sorted(TOOL_REGISTRY) if WILDCARD in rec.applies_to else [t for t in rec.applies_to if t != WILDCARD]


def test_t1_step_and_applies_to_tools_are_registered():
    assert TOOL_REGISTRY
    for rec in STORE.records:
        for t in rec.applies_to:
            assert t == WILDCARD or t in TOOL_REGISTRY, (rec.code, t)
        for s in rec.steps:
            assert s.tool in TOOL_REGISTRY, (rec.code, s.tool)


def test_t2_tool_tokens_in_fix_are_steps():
    for rec in STORE.records:
        step_tools = {s.tool for s in rec.steps}
        for token in TOOL_RE.findall(rec.fix):
            assert token in step_tools and token in TOOL_REGISTRY, (rec.code, token)


def test_t3_step_tools_are_registered_and_not_the_failing_tool():
    for rec in STORE.records:
        for s in rec.steps:
            assert s.tool in TOOL_REGISTRY, (rec.code, s.tool)
            for tool in _tools_for(rec):
                out = resolve(rec.code, tool, STORE)
                if out is not None:
                    assert all(x["tool"] != tool for x in out.steps), (rec.code, tool)


def test_t4_empty_steps_imply_escalate_and_payload_never_names_failing_tool():
    for rec in STORE.records:
        assert rec.steps or rec.escalate
        for tool in _tools_for(rec):
            out = resolve(rec.code, tool, STORE)
            if out is None:
                continue
            assert all(s["tool"] != tool for s in out.steps), (rec.code, tool)
            assert not re.search(rf"\b{tool}\b", json.dumps(out.as_dict())), (rec.code, tool)


def test_t6_codes_without_record_equal_silent_set():
    assert set(ErrorCode) - STORE.codes() == set(SILENT)


def test_t11_size_caps():
    for rec in STORE.records:
        assert len(rec.fix) <= MAX_FIX_CHARS and len(rec.steps) <= MAX_STEPS
        assert all(0 < len(st.why) <= MAX_WHY_CHARS for st in rec.steps)
        for tool in _tools_for(rec):
            out = resolve(rec.code, tool, STORE)
            if out is not None:
                assert len(json.dumps(out.as_dict())) <= MAX_PAYLOAD_CHARS, (rec.code, tool)


def test_resolver_first_hit_order_and_drop_semantics():
    # specific tool beats "*"
    out = resolve(ErrorCode.RESOURCE_ALREADY_EXISTS, "arango_create_graph", STORE)
    assert [s["tool"] for s in out.steps] == ["arango_list_graphs"]
    # "*" fallback; the failing tool's own step is dropped
    out = resolve(ErrorCode.COLLECTION_NOT_FOUND, "arango_create_collection", STORE)
    assert [s["tool"] for s in out.steps] == ["arango_list_collections"]
    # all steps dropped on a non-escalating record -> no recovery
    assert resolve(ErrorCode.DOCUMENT_NOT_FOUND, "arango_query", STORE) is None
    # escalate-only record survives with no steps
    out = resolve(ErrorCode.SERVER_COMPONENT_UNAVAILABLE, "arango_query", STORE)
    assert out.steps == () and out.escalate
    # silent codes and the root resolve to nothing; string codes accepted
    assert resolve(ErrorCode.DB_OPERATION_FAILED, "arango_query", STORE) is None
    assert resolve("internal.unexpected", "arango_query", STORE) is None
    assert resolve("index.not_found", "arango_query", STORE) is not None


def test_resolver_falls_through_to_parent_code():
    child = ErrorCode.COLLECTION_NOT_FOUND
    parent = PARENT[child]
    rec = parse_records(
        f'- code: {parent.value}\n  applies_to: ["*"]\n  fix: "family fix"\n  steps:\n'
        "    - tool: arango_list_collections\n      why: \"Shows what exists.\"\n"
    )
    from mcp_arangodb_async.recovery.store import Store

    out = resolve(child, "arango_query", Store(rec))
    assert out is not None and out.fix == "family fix"
    assert chain(child)[1] is parent


def test_resolve_signature_has_no_session_or_counter_argument():
    params = list(inspect.signature(resolve).parameters)
    assert params[:2] == ["code", "tool"]
    assert not {"session", "session_state", "counter", "unloaded", "attempts"} & set(params)
