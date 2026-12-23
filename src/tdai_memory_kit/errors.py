"""Typed error hierarchy for tdai-memory-kit."""

from __future__ import annotations


class TdaiError(Exception):
    """Base error for all tdai-memory-kit failures."""


class TdaiConfigError(TdaiError):
    """Raised when required configuration is missing or malformed."""


class TdaiValidationError(TdaiError):
    """Raised when client-side contract validation fails (e.g. timestamp format)."""


class TdaiExperimentalDisabledError(TdaiError):
    """Raised when an experimental endpoint is called without explicit opt-in."""


class TdaiConnectionError(TdaiError):
    """Raised when MemoryCore or MemoryKnowledge cannot be reached."""


class TdaiApiError(TdaiError):
    """Raised when the remote service returns a non-2xx status or non-zero RPC code."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        rpc_code: int | str | None = None,
        endpoint: str | None = None,
        body: object | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.rpc_code = rpc_code
        self.endpoint = endpoint
        self.body = body


class TdaiAuthError(TdaiApiError):
    """Raised on 401/403 responses from either auth plane."""
