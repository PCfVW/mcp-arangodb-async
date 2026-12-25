"""Pure recovery resolver: first hit along the static cause chain wins.

No session, counter or other temporal state is an input (Q-008).

[source: __reports__/tools-refactor/04-error_routed_help_architecture_v1.md C3, C4]
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Tuple, Union

from ..errors import ErrorCode, chain
from .store import WILDCARD, Store, load_store


@dataclass(frozen=True)
class Recovery:
    """A resolved payload: advice text, ordered steps, escalate flag."""

    fix: str
    steps: Tuple[Dict[str, Any], ...]
    escalate: bool

    def as_dict(self) -> Dict[str, Any]:
        return {"fix": self.fix, "steps": [dict(s) for s in self.steps], "escalate": self.escalate}


@lru_cache(maxsize=1)
def _default_store() -> Store:
    return load_store()


def resolve(code: Union[ErrorCode, str], tool: str, store: Store = None) -> Union[Recovery, None]:
    """Return the recovery for ``(code, tool)`` or ``None`` (no recovery).

    Lookup per code on the chain: ``(code, tool)`` then ``(code, "*")``; the first
    record found wins. Steps equal to the failing tool are dropped; if that leaves
    no steps on a non-escalating record, or the prose names the failing tool, the
    result is ``None``.
    """
    store = store if store is not None else _default_store()
    start = code if isinstance(code, ErrorCode) else ErrorCode(code)
    for c in chain(start):
        rec = store.get(c, tool) or store.get(c, WILDCARD)
        if rec is None:
            continue
        steps: List[Dict[str, Any]] = [
            {"tool": s.tool, "why": s.why} for s in rec.steps if s.tool != tool
        ]
        if re.search(rf"\b{re.escape(tool)}\b", rec.fix) or (not steps and not rec.escalate):
            return None
        return Recovery(fix=rec.fix, steps=tuple(steps), escalate=rec.escalate)
    return None
