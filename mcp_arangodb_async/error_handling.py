"""Uniform error handling for tool handlers.

Lives in its own module (not handlers.py) so that ``tool_registry.register_tool``
can apply ``handle_errors`` to every registered handler without an import cycle
(handlers imports tool_registry).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from arango.database import StandardDatabase
from arango.exceptions import ArangoError

from .errors import ToolFailure, classify_exception, failure_fields

# Keep the historical logger name so log filters and caplog assertions are unchanged.
logger = logging.getLogger("mcp_arangodb_async.handlers")

# Attribute set to True on wrappers returned by handle_errors.
ERROR_HANDLED_ATTR = "__error_handled__"


def handle_errors(func):
    """Decorator to standardize error handling across all handlers.

    This decorator accommodates the dual signature pattern used in the codebase:

    1. Standard handlers: func(db: StandardDatabase, args: Dict[str, Any])
       - Most handlers expect args to be provided
       - Used for operations that require parameters

    2. Parameter-less handlers: func(db: StandardDatabase, args: Optional[Dict[str, Any]] = None)
       - Currently only handle_list_collections uses this pattern
       - Used for operations that don't require parameters (semantic correctness)
       - Supports direct Python usage: handle_list_collections(db) without args

    The decorator checks if args is None and calls the appropriate signature:
    - If args is None: calls func(db) for parameter-less operations
    - If args is provided: calls func(db, args) for standard operations

    This enables the same handler to work in both:
    - MCP context: where args is always a validated dictionary from Pydantic models
    - Direct Python usage: where args might be None for parameter-less operations

    The _invoke_handler function in entry.py provides additional signature detection
    for test compatibility, but this decorator handles the core dual signature support.
    
    Supports both synchronous and asynchronous handlers.

    Idempotent: a function already wrapped (marker ``__error_handled__``) is
    returned unchanged, so ``register_tool`` can apply this decorator itself
    without double wrapping handlers that also carry an explicit
    ``@handle_errors``.
    """
    if getattr(func, ERROR_HANDLED_ATTR, False):
        return func

    import asyncio
    from functools import wraps

    # Common error handling logic
    def handle_exception(e: Exception, func_name: str) -> Dict[str, Any]:
        if isinstance(e, KeyError):
            logger.error(f"Missing required parameter in {func_name}: {e}")
            return {
                "error": f"Missing required parameter: {str(e)}",
                "type": "KeyError",
                **failure_fields(classify_exception(e)),
            }
        elif isinstance(e, ArangoError):
            logger.error(f"ArangoDB error in {func_name}: {e}")
            return {
                "error": f"Database operation failed: {str(e)}",
                "type": "ArangoError",
                **failure_fields(classify_exception(e)),
            }
        else:
            logger.exception(f"Unexpected error in {func_name}")
            return {
                "error": f"Operation failed: {str(e)}",
                # ToolFailure replaces a bare ValueError: keep the wire type identical.
                "type": "ValueError" if isinstance(e, ToolFailure) else type(e).__name__,
                **failure_fields(classify_exception(e)),
            }

    # Check if the function is async
    if asyncio.iscoroutinefunction(func):
        @wraps(func)
        async def async_wrapper(
            db: StandardDatabase, args: Optional[Dict[str, Any]] = None
        ) -> Dict[str, Any]:
            try:
                if args is None:
                    return await func(db)
                else:
                    return await func(db, args)
            except Exception as e:
                return handle_exception(e, func.__name__)
        
        setattr(async_wrapper, ERROR_HANDLED_ATTR, True)
        return async_wrapper
    else:
        @wraps(func)
        def sync_wrapper(
            db: StandardDatabase, args: Optional[Dict[str, Any]] = None
        ) -> Dict[str, Any]:
            try:
                if args is None:
                    return func(db)
                else:
                    return func(db, args)
            except Exception as e:
                return handle_exception(e, func.__name__)
        
        setattr(sync_wrapper, ERROR_HANDLED_ATTR, True)
        return sync_wrapper
