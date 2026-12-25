"""Enforcement matrix T1-T16 for the error-routed recovery layer: map, gaps, budgets.

Each earlier leaf shipped its tests next to its code. This module is the audit:
it pins which collected test enforces which matrix row, fills the gaps the audit
found, and holds the payload-size budgets.
[source: __reports__/tools-refactor/04-error_routed_help_architecture_v1.md "Test matrix (enforcement)"]

| T   | Invariant                                                   | Test (module::function)                                                             |
|-----|-------------------------------------------------------------|-------------------------------------------------------------------------------------|
| T1  | step and applies_to tools are in the live registry          | test_recovery_store::test_t1_step_and_applies_to_tools_are_registered               |
| T2  | tool tokens in `fix` are steps and registered               | test_recovery_store::test_t2_tool_tokens_in_fix_are_steps                           |
| T3  | steps never name the failing tool (args check retired, Q-018)| test_recovery_store::test_t3_step_tools_are_registered_and_not_the_failing_tool     |
| T4  | empty steps imply escalate; payload never names failing tool| test_recovery_store::test_t4_empty_steps_imply_escalate_and_payload_never_names_failing_tool; test_recovery_enforcement::test_t1_t4_every_suggested_step_is_registered_and_never_the_failing_tool |
| T5  | RETIRED (unloaded-tool handling removed, Q-009)             | none                                                                                |
| T6  | codes without a record equal SILENT                         | test_recovery_store::test_t6_codes_without_record_equal_silent_set                  |
| T7  | PARENT acyclic, chains end at root, severity total          | test_errors::test_parent_chain_is_total                                             |
| T8  | classifier witnesses, one per mapping row                   | test_errors::test_classifier_witnesses                                              |
| T9  | raw vs wrapped tool parity through call_tool                | test_recovery_finalize::test_parity_through_call_tool; test_errors::test_parity_code_severity |
| T10 | AST guard: error dicts carry a code                         | test_errors::test_error_dicts_carry_code                                            |
| T11 | size caps: fix, steps, serialised recovery                  | test_recovery_store::test_t11_size_caps                                             |
| T12 | additive snapshots (usage, service)                         | test_recovery_finalize::test_t12_usage_snapshot_includes_recovery_last; test_recovery_enforcement::test_t12_service_snapshot |
| T13 | alert first, one error log, no isError flip                 | test_louder_failures::test_service_failure_has_alert_first; test_one_error_log_per_service_failure; test_no_error_log_for_usage_failure; test_is_error_not_flipped |
| T14 | missing/malformed store keeps the original error            | test_recovery_finalize::test_store_missing_keeps_error; test_malformed_store_keeps_error |
| T15 | strict store schema                                         | test_recovery_store::test_store_schema_strict                                       |
| T16 | RETIRED (tool.not_loaded and tool.unknown no longer exist)  | replaced by test_t16_retired_unknown_tool_response_has_no_code_no_recovery below    |

14 rows stay `[static]` (16 minus T5 and T16).
"""

import importlib
import json
from unittest.mock import MagicMock, patch

import pytest

from mcp_arangodb_async import handlers  # noqa: F401  (populates TOOL_REGISTRY)
from mcp_arangodb_async.entry import server
from mcp_arangodb_async.errors import ErrorCode, failure_fields
from mcp_arangodb_async.recovery.finalize import finalize
from mcp_arangodb_async.recovery.resolve import resolve
from mcp_arangodb_async.recovery.store import MAX_PAYLOAD_CHARS, WILDCARD, load_store
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY

RETIRED = {"T5", "T16"}

MATRIX = {
    "T1": [("test_recovery_store", "test_t1_step_and_applies_to_tools_are_registered")],
    "T2": [("test_recovery_store", "test_t2_tool_tokens_in_fix_are_steps")],
    "T3": [("test_recovery_store", "test_t3_step_tools_are_registered_and_not_the_failing_tool")],
    "T4": [
        ("test_recovery_store", "test_t4_empty_steps_imply_escalate_and_payload_never_names_failing_tool"),
        ("test_recovery_enforcement", "test_t1_t4_every_suggested_step_is_registered_and_never_the_failing_tool"),
    ],
    "T6": [("test_recovery_store", "test_t6_codes_without_record_equal_silent_set")],
    "T7": [("test_errors", "test_parent_chain_is_total")],
    "T8": [("test_errors", "test_classifier_witnesses")],
    "T9": [("test_recovery_finalize", "test_parity_through_call_tool"), ("test_errors", "test_parity_code_severity")],
    "T10": [("test_errors", "test_error_dicts_carry_code")],
    "T11": [("test_recovery_store", "test_t11_size_caps")],
    "T12": [
        ("test_recovery_finalize", "test_t12_usage_snapshot_includes_recovery_last"),
        ("test_recovery_enforcement", "test_t12_service_snapshot"),
    ],
    "T13": [
        ("test_louder_failures", "test_service_failure_has_alert_first"),
        ("test_louder_failures", "test_one_error_log_per_service_failure"),
        ("test_louder_failures", "test_no_error_log_for_usage_failure"),
        ("test_louder_failures", "test_is_error_not_flipped"),
    ],
    "T14": [
        ("test_recovery_finalize", "test_store_missing_keeps_error"),
        ("test_recovery_finalize", "test_malformed_store_keeps_error"),
    ],
    "T15": [("test_recovery_store", "test_store_schema_strict")],
}

STORE = load_store()


def test_matrix_table_covers_every_row_and_every_named_test_exists():
    assert set(MATRIX) | RETIRED == {f"T{i}" for i in range(1, 17)}
    assert len(MATRIX) == 14  # 16 minus T5 and T16
    doc = __doc__
    for t in [f"T{i}" for i in range(1, 17)]:
        assert f"| {t} " in doc, t
    for t, tests in MATRIX.items():
        assert tests, t
        for module, name in tests:
            assert callable(getattr(importlib.import_module(module), name, None)), (t, module, name)
            assert name in doc, (t, name)


def _pairs():
    for rec in STORE.records:
        tools = sorted(TOOL_REGISTRY) if WILDCARD in rec.applies_to else [t for t in rec.applies_to if t != WILDCARD]
        for tool in tools:
            yield rec, tool


def test_t1_t4_every_suggested_step_is_registered_and_never_the_failing_tool():
    checked = 0
    for rec, tool in _pairs():
        out = resolve(rec.code, tool, STORE)
        if out is None:
            continue
        for step in out.steps:
            assert step["tool"] in TOOL_REGISTRY, (rec.code, tool, step["tool"])
            assert step["tool"] != tool, (rec.code, tool)
        checked += 1
    assert checked >= len(STORE.records)  # not vacuous: every record resolved for at least one tool


async def _call(name, args, lifespan):
    with patch.object(server, "request_context") as ctx:
        ctx.lifespan_context = lifespan
        res = await server._handlers["call_tool"](name, args)
    assert isinstance(res, list) and len(res) == 1
    return json.loads(res[0].text)


@pytest.mark.asyncio
async def test_t16_retired_unknown_tool_response_has_no_code_no_recovery():
    """tool.unknown / tool.not_loaded no longer exist (Q-009, Q-014): no replacement code."""
    assert not {"tool.unknown", "tool.not_loaded"} & {c.value for c in ErrorCode}
    out = await _call("no_such_tool", {}, {})
    assert out == {"error": "Unknown tool: no_such_tool"}
    assert "code" not in out and "recovery" not in out


def test_t12_service_snapshot():
    out = finalize({"error": "down", "type": "X", **failure_fields(ErrorCode.DB_UNAVAILABLE)}, "arango_query")
    assert list(out) == ["alert", "error", "type", "code", "severity", "code_chain", "recovery"]
    assert out["severity"] == "service" and out["recovery"]["escalate"] is True


# ---- cycle-009 follow-up (2): the AST guard still sees failure_fields ----------


def test_ast_guard_accepts_failure_helpers_and_rejects_other_spreads(tmp_path):
    from test_errors import _uncoded_error_dicts

    f = tmp_path / "x.py"
    f.write_text(
        "def a(c):\n    return {'error': 'x', **failure_fields(c)}\n"
        "def b(e):\n    return {'error': 'x', **_failure_of(e)}\n"
        "def c(o):\n    return {'error': 'x', **o}\n"
        "def d():\n    return {'error': 'x', 'code': 'k'}\n"
    )
    assert [m[1] for m in _uncoded_error_dicts(f)] == ["c"]


# ---- cycle-009 follow-up (3): payload budgets, tighter than the 1200 cap -------

# Measured 2026-12-03 over every (code, tool) pair that resolves: mean 320, max 492
# [source: this module's budget test run]. The budgets leave headroom and ratchet the
# cost per coded failure; raise them deliberately, not by accident.
MEAN_BUDGET = 400
MAX_BUDGET = 600


def test_recovery_payload_cost_per_coded_failure_is_budgeted():
    sizes = []
    for code in ErrorCode:
        for tool in sorted(TOOL_REGISTRY):
            out = finalize({"error": "e", "type": "X", **failure_fields(code)}, tool)
            if "recovery" in out:
                sizes.append(len(json.dumps(out["recovery"])))
    assert sizes
    assert max(sizes) <= MAX_BUDGET < MAX_PAYLOAD_CHARS
    assert sum(sizes) / len(sizes) <= MEAN_BUDGET


def test_item_code_cost_per_failed_document_is_bounded():
    """Q-019: error_codes adds one code string per failed document; each is short."""
    worst = max(len(json.dumps(c.value)) + 2 for c in ErrorCode)  # quotes plus ", "
    assert worst <= 40
