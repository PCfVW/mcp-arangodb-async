"""Error taxonomy for tool failures: codes, severity, static cause chain.

Pure data plus a classifier. Nothing here holds per-session or temporal state:
the chain is a static property of the code (``PARENT``), so the classifier
returns only the most specific code and ``chain(code)`` is derived.

[source: __reports__/tools-refactor/04-error_routed_help_architecture_v1.md C1-C3]
"""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional

from arango.exceptions import (
    ArangoClientError,
    ArangoError,
    ArangoServerError,
    JWTAuthError,
    JWTExpiredError,
    ServerConnectionError,
)


class ErrorCode(str, Enum):
    """The 17 codes (round-03's 18 minus tool.unknown / tool.not_loaded, plus document.schema_violation, Q-022)."""

    DB_UNAVAILABLE = "db.unavailable"
    DB_ACCESS_DENIED = "db.access_denied"
    DB_TARGET_INVALID = "db.target_invalid"
    COLLECTION_NOT_FOUND = "collection.not_found"
    RESOURCE_ALREADY_EXISTS = "resource.already_exists"
    DOCUMENT_NOT_FOUND = "document.not_found"
    DOCUMENT_CONFLICT = "document.conflict"
    DOCUMENT_INVALID_REFERENCES = "document.invalid_references"
    AQL_INVALID = "aql.invalid"
    GRAPH_NOT_FOUND = "graph.not_found"
    GRAPH_MEMBER_MISSING = "graph.member_missing"
    INDEX_NOT_FOUND = "index.not_found"
    SCHEMA_NOT_FOUND = "schema.not_found"
    DOCUMENT_SCHEMA_VIOLATION = "document.schema_violation"
    DB_OPERATION_FAILED = "db.operation_failed"
    SERVER_COMPONENT_UNAVAILABLE = "server.component_unavailable"
    INTERNAL_UNEXPECTED = "internal.unexpected"


E = ErrorCode

# service 2, usage 13, server 2.
SEVERITY: Dict[ErrorCode, str] = {
    E.DB_UNAVAILABLE: "service",
    E.DB_ACCESS_DENIED: "service",
    E.DB_TARGET_INVALID: "usage",
    E.COLLECTION_NOT_FOUND: "usage",
    E.RESOURCE_ALREADY_EXISTS: "usage",
    E.DOCUMENT_NOT_FOUND: "usage",
    E.DOCUMENT_CONFLICT: "usage",
    E.DOCUMENT_INVALID_REFERENCES: "usage",
    E.AQL_INVALID: "usage",
    E.GRAPH_NOT_FOUND: "usage",
    E.GRAPH_MEMBER_MISSING: "usage",
    E.INDEX_NOT_FOUND: "usage",
    E.SCHEMA_NOT_FOUND: "usage",
    E.DOCUMENT_SCHEMA_VIOLATION: "usage",
    E.DB_OPERATION_FAILED: "usage",
    E.SERVER_COMPONENT_UNAVAILABLE: "server",
    E.INTERNAL_UNEXPECTED: "server",
}

_OP = E.DB_OPERATION_FAILED
_ROOT = E.INTERNAL_UNEXPECTED

# Static parent map; the root has no entry.
PARENT: Dict[ErrorCode, ErrorCode] = {
    E.DB_UNAVAILABLE: _ROOT,
    E.DB_ACCESS_DENIED: _ROOT,
    E.DB_TARGET_INVALID: _ROOT,
    E.COLLECTION_NOT_FOUND: _OP,
    E.RESOURCE_ALREADY_EXISTS: _OP,
    E.DOCUMENT_NOT_FOUND: _OP,
    E.DOCUMENT_CONFLICT: _OP,
    E.DOCUMENT_INVALID_REFERENCES: _ROOT,
    E.AQL_INVALID: _OP,
    E.GRAPH_NOT_FOUND: _OP,
    E.GRAPH_MEMBER_MISSING: _OP,
    E.INDEX_NOT_FOUND: _OP,
    E.SCHEMA_NOT_FOUND: _ROOT,
    E.DOCUMENT_SCHEMA_VIOLATION: _ROOT,
    E.DB_OPERATION_FAILED: _ROOT,
    E.SERVER_COMPONENT_UNAVAILABLE: _ROOT,
}


def chain(code: ErrorCode) -> List[ErrorCode]:
    """Return ``[code, parent, ..., internal.unexpected]``."""
    out = [code]
    while out[-1] in PARENT:
        out.append(PARENT[out[-1]])
    return out


def severity(code: ErrorCode) -> str:
    """Own severity, else the nearest ancestor's."""
    for c in chain(code):
        if c in SEVERITY:
            return SEVERITY[c]
    return "server"


def failure_fields(code: ErrorCode) -> Dict[str, object]:
    """The additive response fields for a code: ``code``, ``severity``, ``code_chain``."""
    return {
        "code": code.value,
        "severity": severity(code),
        "code_chain": [c.value for c in chain(code)],
    }


def item_code(exc: BaseException) -> str:
    """Failure code for one per-item error record; a raising classifier gives the root (C8)."""
    try:
        return classify_exception(exc).value
    except Exception:  # noqa: BLE001
        return ErrorCode.INTERNAL_UNEXPECTED.value


def item_fields(exc: BaseException, phase: Optional[str] = None) -> Dict[str, str]:
    """``code`` and ``severity`` for one per-item error record (output-consistency leaf).

    Same classifier as ``item_code``; ``severity`` is added so every coded batch item
    carries it, not only whole-call failures. A raising classifier gives the root.
    """
    try:
        code = classify_exception(exc, phase)
    except Exception:  # noqa: BLE001
        code = ErrorCode.INTERNAL_UNEXPECTED
    return {"code": code.value, "severity": severity(code)}


def coded_item(code: ErrorCode) -> Dict[str, str]:
    """``code`` and ``severity`` for a per-item record whose code is known, not raised."""
    return {"code": code.value, "severity": severity(code)}


# A validation problem is not a failure of the tool, but its code is a taxonomy member
# (Q-022); these aliases keep the original names importable.
SCHEMA_VIOLATION_CODE = ErrorCode.DOCUMENT_SCHEMA_VIOLATION.value
SCHEMA_VIOLATION_SEVERITY = SEVERITY[ErrorCode.DOCUMENT_SCHEMA_VIOLATION]


def with_batch_severity(result: Dict[str, object], codes: List[str]) -> Dict[str, object]:
    """Set top-level ``severity="service"`` on ``result`` when any item code is service-severity.

    Added to a successful batch response only in that case; the existing keys are
    untouched. ``recovery.finalize`` turns it into the alert key and the error-level
    log notification (the same condition as a whole-call service failure).
    """
    try:
        if any(severity(ErrorCode(c)) == "service" for c in codes):
            result["severity"] = "service"
    except Exception:  # noqa: BLE001 - never turn a response into a failure
        pass
    return result


class ToolFailure(ValueError):
    """A ValueError that carries its ErrorCode (typed replacement for message sniffing).

    Subclasses ValueError so existing ``except ValueError`` handlers and tests
    keep working; ``str(exc)`` is the message unchanged.
    """

    def __init__(self, code: ErrorCode, msg: str) -> None:
        super().__init__(msg)
        self.code = code


# ArangoDB error number -> code. [source: C2 table; errors.dat per R03]
_ERR_NUMBERS: Dict[int, ErrorCode] = {}


def _register(code: ErrorCode, *numbers: int) -> None:
    for n in numbers:
        _ERR_NUMBERS[n] = code


_register(E.DB_UNAVAILABLE, 503, 504, 18, 30, 1457, 1478, 1521)
_register(E.DB_ACCESS_DENIED, 401, 403, 11)
_register(E.DB_TARGET_INVALID, 1228, 1229)
_register(E.COLLECTION_NOT_FOUND, 1203)
_register(E.RESOURCE_ALREADY_EXISTS, 1207, 1925)
_register(E.DOCUMENT_NOT_FOUND, 1202)
_register(E.DOCUMENT_CONFLICT, 1200, 1210)
_register(E.AQL_INVALID, 1501, 1504, 1512, 1540, 1541, 1551, 1552, 1553, 1563, 1578)
_register(E.GRAPH_NOT_FOUND, 1924)
_register(E.GRAPH_MEMBER_MISSING, 1926, 1939)
_register(E.INDEX_NOT_FOUND, 1212)


def classify_exception(exc: BaseException, phase: Optional[str] = None) -> ErrorCode:
    """Map an exception to the most specific ErrorCode (C2).

    ``phase="connect"``: an exception that would otherwise be unclassifiable
    resolves to ``db.unavailable`` rather than the root.
    """
    code = _classify(exc)
    if code is _ROOT and phase == "connect":
        return E.DB_UNAVAILABLE
    return code


def _classify(exc: BaseException) -> ErrorCode:
    if isinstance(exc, ToolFailure):
        return exc.code
    if isinstance(exc, ConnectionAbortedError):
        return E.DB_UNAVAILABLE
    if isinstance(exc, (ServerConnectionError, JWTAuthError, JWTExpiredError)):
        return E.DB_ACCESS_DENIED
    if isinstance(exc, ArangoServerError):
        for number in (exc.error_code, exc.http_code):
            if isinstance(number, int) and number in _ERR_NUMBERS:
                return _ERR_NUMBERS[number]
        if isinstance(exc.http_code, int) and exc.http_code >= 500:
            return E.DB_UNAVAILABLE
        return E.DB_OPERATION_FAILED
    if isinstance(exc, ArangoClientError):
        return _ROOT
    if isinstance(exc, ArangoError):
        return E.DB_OPERATION_FAILED
    return _ROOT
