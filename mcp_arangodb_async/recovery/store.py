"""Strict YAML recovery store and its loader.

The Pydantic models are the format definition (no version field: the package
version is the version; the file ships in the same wheel as this reader).
``parse_records`` is strict and raises; ``load_store`` is the containment
wrapper that never raises and returns an empty store on any problem.

[source: __reports__/tools-refactor/04-error_routed_help_architecture_v1.md C6, C7, C8]
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Tuple, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..errors import ErrorCode

logger = logging.getLogger(__name__)

STORE_PATH = Path(__file__).with_name("recovery.yaml")

WILDCARD = "*"
MAX_FIX_CHARS = 280
MAX_WHY_CHARS = 160
MAX_STEPS = 3
MAX_PAYLOAD_CHARS = 1200

# Codes that intentionally carry no record: the general code and the root.
# (server.component_unavailable has an escalate-only record, so it is not silent.)
SILENT: FrozenSet[ErrorCode] = frozenset(
    {ErrorCode.DB_OPERATION_FAILED, ErrorCode.INTERNAL_UNEXPECTED}
)


class RecoveryStep(BaseModel):
    """One suggested call to another tool of this server.

    No ``args``: the agent builds arguments from its own context (Q-018 a).
    """

    model_config = ConfigDict(extra="forbid")

    tool: str
    why: str = Field(min_length=1, max_length=MAX_WHY_CHARS)


class RecoveryRecord(BaseModel):
    """One authored record: a code, the tools it applies to, and the fix."""

    model_config = ConfigDict(extra="forbid")

    code: ErrorCode
    applies_to: List[str] = Field(min_length=1)
    fix: str = Field(max_length=MAX_FIX_CHARS)
    steps: List[RecoveryStep] = Field(default_factory=list, max_length=MAX_STEPS)
    escalate: bool = False

    @model_validator(mode="after")
    def _empty_steps_imply_escalate(self) -> "RecoveryRecord":
        if not self.steps and not self.escalate:
            raise ValueError("a record with no steps must set escalate: true")
        return self


class Store:
    """Records indexed by ``(code, tool)``; ``tool`` may be ``"*"``."""

    def __init__(self, records: Optional[List[RecoveryRecord]] = None) -> None:
        self.records: List[RecoveryRecord] = list(records or [])
        self._index: Dict[Tuple[ErrorCode, str], RecoveryRecord] = {}
        for rec in self.records:
            for tool in rec.applies_to:
                self._index[(rec.code, tool)] = rec

    def get(self, code: ErrorCode, tool: str) -> Optional[RecoveryRecord]:
        return self._index.get((code, tool))

    def codes(self) -> FrozenSet[ErrorCode]:
        return frozenset(code for code, _ in self._index)


def parse_records(text: str) -> List[RecoveryRecord]:
    """Strictly parse store text; raise on unknown keys, bad code, duplicates."""
    data = yaml.safe_load(text)
    if not isinstance(data, list):
        raise ValueError("recovery store must be a YAML list of records")
    records = [RecoveryRecord.model_validate(item) for item in data]
    seen: set = set()
    for rec in records:
        for tool in rec.applies_to:
            key = (rec.code, tool)
            if key in seen:
                raise ValueError(f"duplicate record for {key[0].value} / {key[1]}")
            seen.add(key)
    return records


def load_store(path: Union[str, Path, None] = None) -> Store:
    """Load the store; on a missing or invalid file log once and return an empty one.

    The SHA-256 of the file bytes is logged once per load (it identifies the
    content that produced a response; nobody writes it by hand).
    """
    target = Path(path) if path is not None else STORE_PATH
    try:
        raw = target.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        records = parse_records(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError, ValueError) as exc:
        logger.error("recovery store unusable (%s): %s", target, exc)
        return Store()
    logger.info("recovery store loaded: %s sha256=%s records=%d", target.name, digest, len(records))
    return Store(records)
