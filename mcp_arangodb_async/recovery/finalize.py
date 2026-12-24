"""Attach ``recovery`` to a failure dict, once, at the tail of ``call_tool``.

Stateless: the payload is a pure function of ``(code, tool)`` and the store.
Containment (C8): any problem here returns the input dict untouched.

[source: __reports__/tools-refactor/04-error_routed_help_architecture_v1.md Flow A, C5, C8]
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from ..errors import ErrorCode
from .resolve import resolve
from .store import SILENT, Store

logger = logging.getLogger(__name__)


SERVICE = "service"

# One imperative sentence, the same for every service failure. It names no tool.
ALERT_TEXT = (
    "Stop and tell the user now: the database service is failing, "
    "so retrying or working around it will not help."
)


def is_service_failure(result: Any) -> bool:
    """True when ``result`` is a dict whose top-level ``severity`` is ``service``.

    The single join point for the loud mechanism: ``finalize`` prepends the
    ``alert`` key on it and ``entry.call_tool`` emits one error-level log
    notification on it. It reads ``severity`` only, not ``code``, so a response
    that carries a service-severity condition without a failure ``code`` (a
    successful batch with a failed item) triggers it the same way. This is also
    the future join point for the ``isError`` topic.
    """
    return isinstance(result, dict) and result.get("severity") == SERVICE


def finalize(result: Any, tool_name: str, store: Store = None) -> Any:
    """Return ``result`` with an additive ``alert`` and ``recovery`` where they apply.

    ``recovery`` triggers on the presence of ``code``. A ``recovery`` already in
    the dict is kept, silent codes get none, and a dict is never mutated: a new
    one is returned. A service-severity result gets ``alert`` as its first key
    and, when it has a recovery, ``recovery.escalate = true``. Usage and server
    results get neither.
    """
    if not isinstance(result, dict):
        return result
    out = result
    try:
        out = _with_recovery(result, tool_name, store)
    except Exception:  # noqa: BLE001 - containment: the original failure must survive
        logger.exception("recovery finalize failed; returning response unchanged")
    if is_service_failure(out) and "alert" not in out:
        if isinstance(out.get("recovery"), dict):
            out = {**out, "recovery": {**out["recovery"], "escalate": True}}
        out = {"alert": ALERT_TEXT, **out}
    return out


def _with_recovery(result: Dict[str, Any], tool_name: str, store: Store = None) -> Dict[str, Any]:
    if "code" not in result or "recovery" in result:
        return result
    code = ErrorCode(result["code"])
    if code in SILENT:
        return result
    found = resolve(code, tool_name, store)
    if found is None:
        return result
    payload: Dict[str, Any] = {
        "fix": found.fix,
        "next_tools": [{"tool": s["tool"], "why": s["why"]} for s in found.steps],
    }
    if found.escalate:
        payload["escalate"] = True
    return {**result, "recovery": payload}
