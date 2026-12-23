"""Tests for the agent skill/rule installer and incremental Claude Code hooks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tdai_memory_kit.config import TdaiConfig
from tdai_memory_kit.errors import TdaiConfigError
from tdai_memory_kit.hooks import handle_claude_stop, parse_transcript_turns
from tdai_memory_kit.installer import apply_install, plan_install


def test_install_claude_skill_and_hooks_is_idempotent(tmp_path: Path) -> None:
    settings_path = tmp_path / ".claude" / "settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text(json.dumps({"permissions": {"allow": ["Bash"]}}), encoding="utf-8")

    actions = plan_install("claude", scope="project", with_hooks=True, cwd=tmp_path)
    msgs = apply_install(actions, force=True)
    assert len(msgs) == 2

    skill_path = tmp_path / ".claude" / "skills" / "tdai-memory" / "SKILL.md"
    assert skill_path.is_file()
    assert "tdai-mem" in skill_path.read_text(encoding="utf-8")

    # Existing settings preserved + hooks wired
    merged = json.loads(settings_path.read_text(encoding="utf-8"))
    assert merged["permissions"] == {"allow": ["Bash"]}
    assert len(merged["hooks"]["SessionStart"]) == 1
    assert len(merged["hooks"]["Stop"]) == 1

    # Running again does not duplicate hooks
    actions2 = plan_install("claude", scope="project", with_hooks=True, cwd=tmp_path)
    apply_install(actions2, force=True)
    merged2 = json.loads(settings_path.read_text(encoding="utf-8"))
    assert len(merged2["hooks"]["SessionStart"]) == 1
    assert len(merged2["hooks"]["Stop"]) == 1


def test_install_codex_hermes_cursor_and_generic(tmp_path: Path) -> None:
    apply_install(plan_install("codex", scope="project", cwd=tmp_path))
    apply_install(plan_install("hermes", scope="project", cwd=tmp_path))
    apply_install(plan_install("cursor", scope="project", cwd=tmp_path))
    generic_out = tmp_path / "custom" / "SKILL.md"
    apply_install(plan_install("generic", target=generic_out))

    assert (tmp_path / ".agents" / "skills" / "tdai-memory" / "SKILL.md").is_file()
    assert (tmp_path / ".hermes" / "skills" / "tdai-memory" / "SKILL.md").is_file()
    assert (tmp_path / ".cursor" / "rules" / "tdai-memory.mdc").is_file()
    assert generic_out.is_file()


def test_install_dry_run_writes_nothing(tmp_path: Path) -> None:
    actions = plan_install("claude", scope="project", with_hooks=True, cwd=tmp_path)
    out = apply_install(actions, dry_run=True)
    assert all(line.startswith("[dry-run]") for line in out)
    assert not (tmp_path / ".claude").exists()


def test_install_rejects_unsupported_hooks(tmp_path: Path) -> None:
    with pytest.raises(TdaiConfigError):
        plan_install("codex", scope="project", with_hooks=True, cwd=tmp_path)


def test_parse_transcript_turns_handles_blocks_and_cursor(tmp_path: Path) -> None:
    transcript = tmp_path / "transcript.jsonl"
    lines = [
        json.dumps(
            {
                "type": "user",
                "timestamp": "2026-12-23T08:00:00.123Z",
                "message": {"role": "user", "content": "Hello"},
            }
        ),
        json.dumps(
            {
                "type": "assistant",
                "timestamp": "2026-12-23T08:00:01.456Z",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "Hi there!"}],
                },
            }
        ),
        json.dumps({"type": "system", "message": {"role": "system", "content": "skip me"}}),
    ]
    transcript.write_text("\n".join(lines) + "\n", encoding="utf-8")

    turns, cursor = parse_transcript_turns(transcript, start_line=0)
    assert cursor == 3
    assert [t["role"] for t in turns] == ["user", "assistant"]
    assert turns[1]["content"] == "Hi there!"

    turns_after, cursor_after = parse_transcript_turns(transcript, start_line=cursor)
    assert turns_after == []
    assert cursor_after == 3


def test_handle_claude_stop_tracks_cursor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        json.dumps({"role": "user", "content": "first message"}) + "\n",
        encoding="utf-8",
    )
    state_file = tmp_path / "hook-state.json"
    captured: list[list[dict[str, object]]] = []

    def fake_add(self: object, *, session_id: str, messages: list[dict[str, object]]) -> dict:
        captured.append(messages)
        return {"ok": True}

    monkeypatch.setattr("tdai_memory_kit.hooks.TdaiClient.add_conversation", fake_add)

    cfg = TdaiConfig(team_id="team-example", agent_id="agt-example", user_id="usr-example")
    res1 = handle_claude_stop(
        {"session_id": "s1", "transcript_path": str(transcript)},
        cfg,
        state_file=state_file,
    )
    assert res1["captured"] == 1
    assert len(captured) == 1

    # Calling again with no new lines captures nothing
    res2 = handle_claude_stop(
        {"session_id": "s1", "transcript_path": str(transcript)},
        cfg,
        state_file=state_file,
    )
    assert res2["captured"] == 0
    assert len(captured) == 1
