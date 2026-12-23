"""Configuration loading with explicit precedence and zero secret persistence in config.json.

Precedence (highest to lowest):
  1. Explicit CLI overrides passed to load_config()
  2. Environment variables (TDAI_*)
  3. Optional .env file (TDAI_ENV_FILE or ~/.config/tdai-memory-kit/.env)
  4. JSON config file (TDAI_CONFIG or ~/.config/tdai-memory-kit/config.json)
"""

from __future__ import annotations

import contextlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import TdaiConfigError

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "tdai-memory-kit"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.json"
DEFAULT_ENV_PATH = DEFAULT_CONFIG_DIR / ".env"

DEFAULT_CORE_URL = "http://127.0.0.1:8420"
DEFAULT_KNOWLEDGE_URL = "http://127.0.0.1:8424"
DEFAULT_SERVICE_ID = "default"
DEFAULT_TIMEOUT = 15.0

SECRET_ENV_KEYS = (
    "TDAI_GATEWAY_API_KEY",
    "TDAI_USER_KEY",
    "TDAI_KNOWLEDGE_API_KEY",
)


def _parse_bool(value: str | bool | None, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return value.strip().lower() in {"1", "true", "yes", "on"}


def parse_env_file(path: Path) -> dict[str, str]:
    """Minimal .env parser (KEY=VALUE, optional quotes, skips comments/blank lines)."""
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        if key:
            result[key] = val
    return result


def mask_secret(value: str | None) -> str:
    """Return a non-sensitive display preview of a credential."""
    if not value:
        return "<unset>"
    if len(value) <= 8:
        return f"*** (len={len(value)})"
    return f"{value[:4]}...{value[-3:]} (len={len(value)})"


@dataclass(frozen=True)
class TdaiConfig:
    core_url: str = DEFAULT_CORE_URL
    knowledge_url: str = DEFAULT_KNOWLEDGE_URL
    service_id: str = DEFAULT_SERVICE_ID
    team_id: str = ""
    agent_id: str = ""
    user_id: str = ""
    task_id: str = "default"
    gateway_api_key: str = field(default="", repr=False)
    user_key: str = field(default="", repr=False)
    knowledge_api_key: str = field(default="", repr=False)
    timeout: float = DEFAULT_TIMEOUT
    enable_experimental: bool = False
    config_source: str = "defaults"
    env_source: str | None = None

    def normalized_core_url(self) -> str:
        return self.core_url.rstrip("/")

    def normalized_knowledge_url(self) -> str:
        return self.knowledge_url.rstrip("/")

    def require_tenancy(self) -> tuple[str, str, str]:
        missing = [
            name
            for name, val in (
                ("team_id", self.team_id),
                ("agent_id", self.agent_id),
                ("user_id", self.user_id),
            )
            if not val
        ]
        if missing:
            raise TdaiConfigError(
                f"Missing required tenancy field(s): {', '.join(missing)}. "
                "Set them via CLI flags, TDAI_* env vars, or config.json "
                "(run 'tdai-mem init' to scaffold)."
            )
        return self.team_id, self.agent_id, self.user_id

    def tenancy_body(self, *, include_task_id: bool = False) -> dict[str, str]:
        team_id, agent_id, user_id = self.require_tenancy()
        body: dict[str, str] = {
            "team_id": team_id,
            "agent_id": agent_id,
            "user_id": user_id,
        }
        if include_task_id and self.task_id:
            body["task_id"] = self.task_id
        return body

    def safe_summary(self) -> dict[str, Any]:
        """Return config dictionary safe for logs/doctor output (secrets masked)."""
        return {
            "core_url": self.normalized_core_url(),
            "knowledge_url": self.normalized_knowledge_url(),
            "service_id": self.service_id,
            "team_id": self.team_id or "<unset>",
            "agent_id": self.agent_id or "<unset>",
            "user_id": self.user_id or "<unset>",
            "task_id": self.task_id,
            "gateway_api_key": mask_secret(self.gateway_api_key),
            "user_key": mask_secret(self.user_key),
            "knowledge_api_key": mask_secret(self.knowledge_api_key),
            "timeout": self.timeout,
            "enable_experimental": self.enable_experimental,
            "config_source": self.config_source,
            "env_source": self.env_source,
        }


def load_config(
    *,
    config_path: Path | None = None,
    env_path: Path | None = None,
    overrides: dict[str, Any] | None = None,
    environ: dict[str, str] | None = None,
) -> TdaiConfig:
    """Load TdaiConfig respecting explicit precedence and validating URLs/timeout."""
    env = dict(os.environ if environ is None else environ)
    overrides = {k: v for k, v in (overrides or {}).items() if v is not None}

    resolved_config_path = (
        config_path
        if config_path is not None
        else Path(env["TDAI_CONFIG"]).expanduser()
        if env.get("TDAI_CONFIG")
        else DEFAULT_CONFIG_PATH
    )
    resolved_env_path = (
        env_path
        if env_path is not None
        else Path(env["TDAI_ENV_FILE"]).expanduser()
        if env.get("TDAI_ENV_FILE")
        else DEFAULT_ENV_PATH
    )

    file_data: dict[str, Any] = {}
    config_source = "defaults"
    if resolved_config_path.is_file():
        try:
            parsed = json.loads(resolved_config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise TdaiConfigError(f"Invalid JSON in {resolved_config_path}: {exc}") from exc
        if not isinstance(parsed, dict):
            raise TdaiConfigError(f"Config file {resolved_config_path} must contain a JSON object.")
        file_data = parsed
        config_source = str(resolved_config_path)

    dotenv_data = parse_env_file(resolved_env_path)
    env_source = str(resolved_env_path) if dotenv_data else None

    def pick(field_name: str, env_key: str, default: Any) -> Any:
        if field_name in overrides:
            return overrides[field_name]
        if env.get(env_key):
            return env[env_key]
        if dotenv_data.get(env_key):
            return dotenv_data[env_key]
        if file_data.get(field_name) not in (None, ""):
            return file_data[field_name]
        return default

    raw_timeout = pick("timeout", "TDAI_TIMEOUT", DEFAULT_TIMEOUT)
    try:
        timeout = float(raw_timeout)
    except (TypeError, ValueError) as exc:
        raise TdaiConfigError(f"Invalid timeout value: {raw_timeout!r}") from exc
    if timeout <= 0:
        raise TdaiConfigError(f"Timeout must be positive, got {timeout}")

    core_url = str(pick("core_url", "TDAI_CORE_URL", DEFAULT_CORE_URL)).strip()
    knowledge_url = str(pick("knowledge_url", "TDAI_KNOWLEDGE_URL", DEFAULT_KNOWLEDGE_URL)).strip()
    for label, url in (("core_url", core_url), ("knowledge_url", knowledge_url)):
        if not (url.startswith("http://") or url.startswith("https://")):
            raise TdaiConfigError(f"{label} must start with http:// or https://, got {url!r}")

    return TdaiConfig(
        core_url=core_url,
        knowledge_url=knowledge_url,
        service_id=str(pick("service_id", "TDAI_SERVICE_ID", DEFAULT_SERVICE_ID)).strip(),
        team_id=str(pick("team_id", "TDAI_TEAM_ID", "")).strip(),
        agent_id=str(pick("agent_id", "TDAI_AGENT_ID", "")).strip(),
        user_id=str(pick("user_id", "TDAI_USER_ID", "")).strip(),
        task_id=str(pick("task_id", "TDAI_TASK_ID", "default")).strip() or "default",
        gateway_api_key=str(pick("gateway_api_key", "TDAI_GATEWAY_API_KEY", "")).strip(),
        user_key=str(pick("user_key", "TDAI_USER_KEY", "")).strip(),
        knowledge_api_key=str(pick("knowledge_api_key", "TDAI_KNOWLEDGE_API_KEY", "")).strip(),
        timeout=timeout,
        enable_experimental=_parse_bool(
            pick("enable_experimental", "TDAI_ENABLE_EXPERIMENTAL", False), default=False
        ),
        config_source=config_source,
        env_source=env_source,
    )


def write_config_template(
    *,
    config_path: Path = DEFAULT_CONFIG_PATH,
    env_path: Path = DEFAULT_ENV_PATH,
    core_url: str = DEFAULT_CORE_URL,
    knowledge_url: str = DEFAULT_KNOWLEDGE_URL,
    service_id: str = DEFAULT_SERVICE_ID,
    team_id: str = "",
    agent_id: str = "",
    user_id: str = "",
    force: bool = False,
) -> tuple[Path, Path]:
    """Write non-secret config.json and secret .env template with restrictive permissions."""
    if config_path.exists() and not force:
        raise TdaiConfigError(f"{config_path} already exists (use --force to overwrite).")
    if env_path.exists() and not force:
        raise TdaiConfigError(f"{env_path} already exists (use --force to overwrite).")

    config_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "core_url": core_url.rstrip("/"),
        "knowledge_url": knowledge_url.rstrip("/"),
        "service_id": service_id,
        "team_id": team_id,
        "agent_id": agent_id,
        "user_id": user_id,
        "task_id": "default",
        "timeout": DEFAULT_TIMEOUT,
        "enable_experimental": False,
    }
    config_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    env_template = (
        "# tdai-memory-kit secrets (never commit this file)\n"
        "# Gateway API key sent as: Authorization: Bearer <key> (optional if Core allows unauth)\n"
        "TDAI_GATEWAY_API_KEY=\n"
        "# Management plane key sent as: x-tdai-user-key (required for /v3/meta/*)\n"
        "TDAI_USER_KEY=\n"
        "# Knowledge Service key for MemoryKnowledge (wiki / code-graph)\n"
        "TDAI_KNOWLEDGE_API_KEY=\n"
    )
    env_path.write_text(env_template, encoding="utf-8")
    with contextlib.suppress(OSError):
        os.chmod(env_path, 0o600)
    return config_path, env_path
