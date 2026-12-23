"""API contract metadata, endpoint stability matrix, and timestamp validation.

Grounded in public TencentCloud/TencentDB-Agent-Memory v3 API conventions (MIT).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from .errors import TdaiValidationError

TARGET_CORE_VERSION = "v2.0.4"

# Core >= v2.0.3 strictly requires UTC ISO 8601 with millisecond precision and trailing 'Z'.
_UTC_ISO_MS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

StabilityLevel = Literal["stable", "experimental"]
ServicePlane = Literal["core", "meta", "knowledge"]


@dataclass(frozen=True)
class EndpointContract:
    path: str
    plane: ServicePlane
    stability: StabilityLevel
    description: str


ENDPOINT_CONTRACTS: tuple[EndpointContract, ...] = (
    EndpointContract("/health", "core", "stable", "Core liveness probe"),
    EndpointContract("/v3/conversation/add", "core", "stable", "Append L0 conversation turns"),
    EndpointContract("/v3/conversation/search", "core", "stable", "Search L0 raw transcripts"),
    EndpointContract("/v3/conversation/count", "core", "stable", "Count L0 conversation records"),
    EndpointContract("/v3/conversation/delete", "core", "stable", "Batch delete L0 turns/sessions"),
    EndpointContract("/v3/atomic/search", "core", "stable", "Search L1 atomic memories"),
    EndpointContract("/v3/scenario/ls", "core", "stable", "List L2 scenario blocks"),
    EndpointContract("/v3/scenario/read", "core", "stable", "Read L2 scenario block by path"),
    EndpointContract("/v3/core/read", "core", "stable", "Read L3 persona/doctrine"),
    EndpointContract("/v3/knowledge/list", "core", "stable", "List registered knowledge assets"),
    EndpointContract("/v3/meta/team/list", "meta", "stable", "List accessible teams"),
    EndpointContract("/v3/meta/agent/list", "meta", "stable", "List agents in a team"),
    EndpointContract("/v3/meta/agent/get", "meta", "stable", "Fetch single agent details"),
    EndpointContract("/v3/wiki/list", "knowledge", "stable", "List LLM-Wiki knowledge bases"),
    EndpointContract("/v3/wiki/search", "knowledge", "stable", "Search inside a wiki asset"),
    EndpointContract(
        "/v3/code-graph/search", "knowledge", "stable", "Search indexed code graph symbols"
    ),
    EndpointContract(
        "/v3/code-graph/explore", "knowledge", "stable", "Explore call paths & dependencies"
    ),
    EndpointContract(
        "/v3/skill/search",
        "core",
        "experimental",
        "Search skills (no public OpenAPI schema yet; opt-in only)",
    ),
)

VALID_L1_TYPES = frozenset(
    {"work_fact", "work_method", "work_task", "instruction", "episodic", "persona"}
)


def utc_iso_ms(dt: datetime | None = None) -> str:
    """Return a UTC ISO 8601 timestamp with millisecond precision and trailing 'Z'."""
    current = datetime.now(timezone.utc) if dt is None else dt.astimezone(timezone.utc)
    return current.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def validate_utc_iso_ms(value: str) -> str:
    """Ensure a timestamp matches YYYY-MM-DDTHH:MM:SS.mmmZ required by Core >= v2.0.3."""
    if not isinstance(value, str) or not _UTC_ISO_MS_RE.match(value):
        raise TdaiValidationError(
            f"Invalid timestamp {value!r}. Expected UTC ISO 8601 with milliseconds "
            "and trailing 'Z', e.g. '2026-12-23T08:15:30.000Z'."
        )
    # Also confirm calendar validity (e.g. reject month 13).
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError as exc:
        raise TdaiValidationError(f"Invalid calendar timestamp {value!r}: {exc}") from exc
    return value
