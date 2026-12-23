"""Lightweight lifecycle hook handlers for agents that expose hook payloads on stdin.

Currently supports Claude Code's JSON stdin contract:
  - SessionStart: recalls concise L2 scene list + recent L1/L3 summary to stdout
  - Stop: incrementally captures new user/assistant turns from transcript_path to L0
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from .client import TdaiClient
from .config import DEFAULT_CONFIG_DIR, TdaiConfig
from .contracts import utc_iso_ms
from .errors import TdaiError

DEFAULT_STATE_FILE = DEFAULT_CONFIG_DIR / "hook-state.json"


def _load_state(state_file: Path) -> dict[str, int]:
    if not state_file.is_file():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): int(v) for k, v in data.items() if isinstance(v, (int, float))}


def _save_state(state_file: Path, state: dict[str, int]) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _extract_text(content: Any) -> str:
    """Extract plain text from string or Claude JSONL content block arrays."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        return "\n".join(parts).strip()
    return ""


def parse_transcript_turns(
    transcript_path: Path, *, start_line: int = 0
) -> tuple[list[dict[str, str]], int]:
    """Read new user/assistant messages from a JSONL transcript starting at start_line."""
    if not transcript_path.is_file():
        return [], start_line

    raw_lines = transcript_path.read_text(encoding="utf-8", errors="replace").splitlines()
    total_lines = len(raw_lines)
    if start_line >= total_lines:
        return [], total_lines

    turns: list[dict[str, str]] = []
    for raw in raw_lines[start_line:]:
        line = raw.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict):
            continue

        msg = record.get("message") if isinstance(record.get("message"), dict) else record
        role = msg.get("role") or record.get("type")
        if role not in {"user", "assistant"}:
            continue
        text = _extract_text(msg.get("content"))
        if not text:
            continue

        raw_ts = record.get("timestamp")
        ts = _normalize_timestamp(raw_ts)
        turns.append({"role": role, "content": text, "timestamp": ts})

    return turns, total_lines


def _normalize_timestamp(value: Any) -> str:
    if isinstance(value, str) and value.endswith("Z") and "." in value:
        return value
    return utc_iso_ms()


def handle_claude_session_start(
    payload: dict[str, Any],
    config: TdaiConfig,
) -> str:
    """Return concise recalled memory text for SessionStart stdout injection."""
    client = TdaiClient(config)
    sections: list[str] = []

    try:
        core = client.read_core()
        core_content = core.get("content") if isinstance(core, dict) else None
        if isinstance(core_content, str) and core_content.strip():
            sections.append(f"## Core Doctrine (L3)\n{core_content.strip()[:1200]}")
    except TdaiError as exc:
        print(f"[tdai-mem hook] core/read failed: {exc}", file=sys.stderr)

    try:
        scenes = client.list_scenes()
        if scenes:
            names = [
                str(s.get("path") or s.get("name") or s) if isinstance(s, dict) else str(s)
                for s in scenes[:12]
            ]
            sections.append(
                "## Available Memory Scenes (L2)\n"
                + "\n".join(f"- {name}" for name in names)
                + "\nUse `tdai-mem scene read <path>` to load details on demand."
            )
    except TdaiError as exc:
        print(f"[tdai-mem hook] scenario/ls failed: {exc}", file=sys.stderr)

    if not sections:
        return ""
    return "# TencentDB Agent Memory Context\n\n" + "\n\n".join(sections) + "\n"


def handle_claude_stop(
    payload: dict[str, Any],
    config: TdaiConfig,
    *,
    state_file: Path = DEFAULT_STATE_FILE,
    max_turns_per_flush: int = 40,
) -> dict[str, Any]:
    """Capture incremental turns from a Claude Code Stop event into L0."""
    session_id = str(payload.get("session_id") or "").strip()
    transcript_raw = str(payload.get("transcript_path") or "").strip()
    if not session_id or not transcript_raw:
        return {"captured": 0, "skipped": "missing session_id or transcript_path"}

    transcript_path = Path(transcript_raw).expanduser()
    state = _load_state(state_file)
    state_key = f"claude:{session_id}"
    last_line = state.get(state_key, 0)

    turns, new_line_count = parse_transcript_turns(transcript_path, start_line=last_line)
    if not turns:
        if new_line_count != last_line:
            state[state_key] = new_line_count
            _save_state(state_file, state)
        return {"captured": 0, "session_id": session_id}

    batch = turns[-max_turns_per_flush:]
    client = TdaiClient(config)
    client.add_conversation(session_id=session_id, messages=batch)

    state[state_key] = new_line_count
    _save_state(state_file, state)
    return {"captured": len(batch), "session_id": session_id, "cursor": new_line_count}
