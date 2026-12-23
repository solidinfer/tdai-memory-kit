"""Unofficial CLI, skills, hooks, and optional MCP wrapper for TencentDB Agent Memory."""

from .client import TdaiClient
from .config import TdaiConfig, load_config
from .contracts import TARGET_CORE_VERSION
from .errors import (
    TdaiApiError,
    TdaiAuthError,
    TdaiConfigError,
    TdaiConnectionError,
    TdaiError,
    TdaiExperimentalDisabledError,
    TdaiValidationError,
)

__version__ = "0.1.0"

__all__ = [
    "TARGET_CORE_VERSION",
    "TdaiApiError",
    "TdaiAuthError",
    "TdaiClient",
    "TdaiConfig",
    "TdaiConfigError",
    "TdaiConnectionError",
    "TdaiError",
    "TdaiExperimentalDisabledError",
    "TdaiValidationError",
    "__version__",
    "load_config",
]
