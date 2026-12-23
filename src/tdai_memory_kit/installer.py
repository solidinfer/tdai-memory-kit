"""Install lightweight SKILL.md, Cursor rules, and optional hooks into agent folders."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .errors import TdaiConfigError

AgentName = Literal["claude", "codex", "agents", "hermes", "cursor", "generic"]
InstallScope = Literal["user", "project"]

SKILL_MARKDOWN = """---
name: tdai-memory
description: Store and recall L0-L3 memory, wiki, and code-graph via `tdai-mem`.
---

# TencentDB Agent Memory (`tdai-mem`)

Use `tdai-mem` to search and persist shared agent memory without bloating context with tool schemas.

## Quick Checks

```bash
tdai-mem doctor
tdai-mem doctor --probe
```

## Common Operations

- Search L1 structured facts (default):
  ```bash
  tdai-mem search "<keywords>" --layer l1 --limit 5
  ```
- Search L0 raw conversation transcripts:
  ```bash
  tdai-mem search "<keywords>" --layer l0 --limit 5
  ```
- List / read L2 scenario blocks:
  ```bash
  tdai-mem scene ls
  tdai-mem scene read "<path>"
  ```
- Read L3 persona / doctrine:
  ```bash
  tdai-mem core read
  ```
- Record a durable note or decision to L0:
  ```bash
  tdai-mem add --session "<session-id>" --role user --content "<concise fact or decision>"
  ```
- Query Knowledge Service (LLM-Wiki & Code-Graph):
  ```bash
  tdai-mem wiki list
  tdai-mem wiki search --wiki-id "<wiki-id>" "<keywords>"
  tdai-mem code-graph search --graph-id "<cg-id>" "<symbol>"
  tdai-mem code-graph explore --graph-id "<cg-id>" "<query>"
  ```

## Discipline

- Never store API keys, tokens, passwords, or private credentials in memory.
- L1/L2 extraction is async; new L0 turns show in L0 search immediately, not in L1.
- Never assume `/health` green means auth works; verify with `tdai-mem doctor` (`/v3/meta/*`).
"""

CURSOR_RULE_MDC = """---
description: Use tdai-mem CLI to recall and persist project memory in TencentDB Agent Memory.
alwaysApply: false
---

When you need prior decisions, project history, wiki knowledge, or code-graph context:
- Run `tdai-mem search "<keywords>" --layer l1 --limit 5` for distilled facts.
- Run `tdai-mem search "<keywords>" --layer l0 --limit 5` for raw transcripts.
- Run `tdai-mem scene ls` and `tdai-mem scene read "<path>"` for scenario playbooks.
- Run `tdai-mem wiki search --wiki-id "<id>" "<keywords>"` for wiki docs.
- Never write secrets or credentials to memory.
- Run `tdai-mem doctor` if commands fail with auth or connection errors.
"""


@dataclass(frozen=True)
class InstallAction:
    kind: Literal["write_file", "merge_json"]
    path: Path
    summary: str
    content: str


def _resolve_base(scope: InstallScope, cwd: Path | None = None) -> Path:
    return Path.home() if scope == "user" else (cwd or Path.cwd())


def _merge_claude_hooks(settings_path: Path) -> str:
    existing: dict[str, object] = {}
    if settings_path.is_file():
        loaded = json.loads(settings_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise TdaiConfigError(f"{settings_path} must contain a JSON object.")
        existing = loaded

    hooks = existing.get("hooks")
    if hooks is None:
        hooks = {}
    if not isinstance(hooks, dict):
        raise TdaiConfigError(f"{settings_path} 'hooks' field must be an object.")

    desired = {
        "SessionStart": "tdai-mem hook claude-start",
        "Stop": "tdai-mem hook claude-stop",
    }
    for event_name, cmd in desired.items():
        entries = hooks.get(event_name)
        if not isinstance(entries, list):
            entries = []
        already_present = any(
            isinstance(entry, dict)
            and isinstance(entry.get("hooks"), list)
            and any(isinstance(h, dict) and h.get("command") == cmd for h in entry["hooks"])
            for entry in entries
        )
        if not already_present:
            entries.append({"hooks": [{"type": "command", "command": cmd}]})
        hooks[event_name] = entries

    existing["hooks"] = hooks
    return json.dumps(existing, indent=2) + "\n"


def plan_install(
    agent: str,
    *,
    scope: InstallScope = "project",
    with_hooks: bool = False,
    target: Path | None = None,
    cwd: Path | None = None,
) -> list[InstallAction]:
    """Compute exact file writes required to integrate an agent with tdai-mem."""
    normalized = agent.strip().lower()
    base = _resolve_base(scope, cwd)
    actions: list[InstallAction] = []

    if normalized == "claude":
        skill_path = base / ".claude" / "skills" / "tdai-memory" / "SKILL.md"
        actions.append(
            InstallAction("write_file", skill_path, "Install Claude Code skill", SKILL_MARKDOWN)
        )
        if with_hooks:
            settings_path = base / ".claude" / "settings.json"
            merged = _merge_claude_hooks(settings_path)
            actions.append(
                InstallAction(
                    "merge_json",
                    settings_path,
                    "Add SessionStart/Stop hooks for tdai-mem",
                    merged,
                )
            )
    elif normalized in {"codex", "agents"}:
        skill_path = base / ".agents" / "skills" / "tdai-memory" / "SKILL.md"
        actions.append(
            InstallAction("write_file", skill_path, f"Install {normalized} skill", SKILL_MARKDOWN)
        )
        if with_hooks:
            raise TdaiConfigError(
                f"Automatic lifecycle hooks are not supported for '{normalized}' yet. "
                "Install the skill without --with-hooks."
            )
    elif normalized == "hermes":
        skill_path = base / ".hermes" / "skills" / "tdai-memory" / "SKILL.md"
        actions.append(
            InstallAction("write_file", skill_path, "Install Hermes skill", SKILL_MARKDOWN)
        )
        if with_hooks:
            raise TdaiConfigError(
                "For Hermes native hooks, use a thin Hermes plugin adapter calling tdai-mem; "
                "install the skill without --with-hooks."
            )
    elif normalized == "cursor":
        rule_path = base / ".cursor" / "rules" / "tdai-memory.mdc"
        actions.append(
            InstallAction("write_file", rule_path, "Install Cursor rule", CURSOR_RULE_MDC)
        )
        if with_hooks:
            raise TdaiConfigError(
                "Automatic lifecycle hooks are not supported for 'cursor'. "
                "Install the rule without --with-hooks, or use optional 'tdai-mem-mcp'."
            )
    elif normalized == "generic":
        if target is None:
            raise TdaiConfigError("--target <path> is required when agent is 'generic'.")
        actions.append(
            InstallAction("write_file", target, "Write portable SKILL.md", SKILL_MARKDOWN)
        )
    else:
        raise TdaiConfigError(
            f"Unsupported agent {agent!r}. "
            "Choose from: claude, codex, agents, hermes, cursor, generic."
        )

    return actions


def apply_install(
    actions: list[InstallAction],
    *,
    dry_run: bool = False,
    force: bool = False,
) -> list[str]:
    """Execute planned installation actions safely."""
    messages: list[str] = []
    for action in actions:
        if action.kind == "write_file" and action.path.exists() and not force and not dry_run:
            raise TdaiConfigError(f"{action.path} already exists (use --force to overwrite).")
        if dry_run:
            messages.append(f"[dry-run] {action.summary} -> {action.path}")
            continue
        action.path.parent.mkdir(parents=True, exist_ok=True)
        action.path.write_text(action.content, encoding="utf-8")
        messages.append(f"[ok] {action.summary} -> {action.path}")
    return messages
