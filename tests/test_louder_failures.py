"""Louder failures: alert key and escalate for service severity; log notification once."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from mcp_arangodb_async.entry import server
from mcp_arangodb_async.errors import SEVERITY, ErrorCode, ToolFailure
from mcp_arangodb_async.recovery.finalize import ALERT_TEXT, finalize, is_service_failure
from mcp_arangodb_async.recovery.store import load_store
from mcp_arangodb_async.tool_registry import TOOL_REGISTRY


def _service():
    return {"error": "x", "code": "db.unavailable", "severity": "service", "code_chain": ["db.unavailable"]}


def _usage():
    return {"error": "x", "code": "collection.not_found", "severity": "usage", "code_chain": []}


def test_service_failure_has_alert_first():
    """T13: service responses lead with alert and escalate; usage responses have neither."""
    out = finalize(_service(), "arango_list_collections")
    assert list(out)[0] == "alert" and out["alert"] == ALERT_TEXT
    assert out["recovery"]["escalate"] is True
    usage = finalize(_usage(), "arango_query")
    assert "alert" not in usage and "escalate" not in usage["recovery"]


def test_alert_is_one_imperative_sentence_naming_no_tool():
    assert ALERT_TEXT.count(".") == 1 and "arango_" not in ALERT_TEXT


def test_service_without_recovery_still_alerts_and_alert_not_duplicated():
    out = finalize({"severity": "service", "ok": 1}, "arango_query")
    assert list(out)[:2] == ["alert", "severity"] and "recovery" not in out
    assert finalize(out, "arango_query") == out


def test_alert_survives_recovery_failure():
    with patch("mcp_arangodb_async.recovery.finalize.resolve", side_effect=RuntimeError("boom")):
        out = finalize(_service(), "arango_query")
    assert list(out)[0] == "alert" and "recovery" not in out


def test_every_service_record_escalates():
    store = load_store()
    service = {c for c, s in SEVERITY.items() if s == "service"}
    recs = [r for r in store.records if r.code in service]
    assert recs and all(r.escalate for r in recs)


def test_is_service_failure_reads_severity_only():
    assert is_service_failure({"severity": "service"})
    assert not is_service_failure({"severity": "usage", "code": "db.unavailable"})
    assert not is_service_failure([{"severity": "service"}])


async def _call(db, exc, session):
    reg = TOOL_REGISTRY["arango_list_collections"]
    with patch.object(server, "request_context") as ctx, patch.object(
        reg, "handler", MagicMock(side_effect=exc)
    ):
        ctx.lifespan_context = {"db": db, "client": MagicMock()}
        ctx.session = session
        res = await server._handlers["call_tool"]("arango_list_collections", {})
    assert isinstance(res, list) and len(res) == 1
    assert not hasattr(res[0], "isError") or res[0].isError in (None, False)
    return json.loads(res[0].text)


@pytest.mark.asyncio
async def test_one_error_log_per_service_failure():
    session = MagicMock()
    session.send_log_message = AsyncMock()
    out = await _call(MagicMock(), ToolFailure(ErrorCode.DB_UNAVAILABLE, "down"), session)
    assert out["severity"] == "service" and list(out)[0] == "alert"
    assert session.send_log_message.await_count == 1
    kwargs = session.send_log_message.await_args.kwargs
    assert kwargs["level"] == "error" and kwargs["data"]["tool"] == "arango_list_collections"
    assert kwargs["data"]["code"] == "db.unavailable"


@pytest.mark.asyncio
async def test_no_error_log_for_usage_failure():
    session = MagicMock()
    session.send_log_message = AsyncMock()
    out = await _call(MagicMock(), ValueError("bad input"), session)
    assert out["severity"] != "service" and "alert" not in out
    assert session.send_log_message.await_count == 0


@pytest.mark.asyncio
async def test_log_notification_failure_does_not_change_response():
    session = MagicMock()
    session.send_log_message = AsyncMock(side_effect=RuntimeError("no transport"))
    out = await _call(MagicMock(), ToolFailure(ErrorCode.DB_UNAVAILABLE, "down"), session)
    assert list(out)[0] == "alert"


@pytest.mark.asyncio
async def test_is_error_not_flipped():
    session = MagicMock()
    session.send_log_message = AsyncMock()
    reg = TOOL_REGISTRY["arango_list_collections"]
    with patch.object(server, "request_context") as ctx, patch.object(
        reg, "handler", MagicMock(side_effect=ToolFailure(ErrorCode.DB_UNAVAILABLE, "down"))
    ):
        ctx.lifespan_context = {"db": MagicMock(), "client": MagicMock()}
        ctx.session = session
        res = await server._handlers["call_tool"]("arango_list_collections", {})
    assert type(res) is list and len(res) == 1
    assert getattr(res[0], "isError", False) is False
