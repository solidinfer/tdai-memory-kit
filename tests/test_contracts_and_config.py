"""Tests for contracts, timestamp validation, and config precedence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tdai_memory_kit.config import load_config, mask_secret, write_config_template
from tdai_memory_kit.contracts import utc_iso_ms, validate_utc_iso_ms
from tdai_memory_kit.errors import TdaiConfigError, TdaiValidationError


def test_utc_iso_ms_roundtrip() -> None:
    ts = utc_iso_ms()
    assert validate_utc_iso_ms(ts) == ts


@pytest.mark.parametrize(
    "bad_ts",
    [
        "2026-12-23T08:15:30Z",  # missing milliseconds
        "2026-12-23T08:15:30.123+07:00",  # timezone offset rejected
        "2026-13-01T00:00:00.000Z",  # invalid month
        "not-a-timestamp",
        "",
    ],
)
def test_validate_utc_iso_ms_rejects_invalid(bad_ts: str) -> None:
    with pytest.raises(TdaiValidationError):
        validate_utc_iso_ms(bad_ts)


def test_mask_secret_never_leaks_full_value() -> None:
    assert mask_secret("") == "<unset>"
    assert mask_secret("short") == "*** (len=5)"
    masked = mask_secret("sk-mem-super-secret-value")
    assert "super-secret" not in masked
    assert masked.startswith("sk-m...")


def test_config_precedence(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    env_file = tmp_path / ".env"

    cfg_file.write_text(
        json.dumps(
            {
                "core_url": "http://from-file:8420",
                "team_id": "team-file",
                "agent_id": "agt-file",
                "user_id": "usr-file",
            }
        ),
        encoding="utf-8",
    )
    env_file.write_text(
        "TDAI_CORE_URL=http://from-dotenv:8420\n"
        "TDAI_USER_KEY=sk-mem-from-dotenv\n"
        "TDAI_TEAM_ID=team-dotenv\n",
        encoding="utf-8",
    )

    cfg = load_config(
        config_path=cfg_file,
        env_path=env_file,
        environ={"TDAI_TEAM_ID": "team-env"},
        overrides={"agent_id": "agt-cli"},
    )
    assert cfg.core_url == "http://from-dotenv:8420"
    assert cfg.team_id == "team-env"
    assert cfg.agent_id == "agt-cli"
    assert cfg.user_id == "usr-file"
    assert cfg.user_key == "sk-mem-from-dotenv"
    assert "sk-mem-from-dotenv" not in repr(cfg)
    assert "sk-mem-from-dotenv" not in json.dumps(cfg.safe_summary())


def test_write_config_template_keeps_secrets_out_of_json(tmp_path: Path) -> None:
    cfg_path, env_path = write_config_template(
        config_path=tmp_path / "config.json",
        env_path=tmp_path / ".env",
        team_id="team-example",
        agent_id="agt-example",
        user_id="usr-example",
    )
    parsed = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "user_key" not in parsed
    assert "gateway_api_key" not in parsed
    assert "knowledge_api_key" not in parsed
    assert "TDAI_USER_KEY=" in env_path.read_text(encoding="utf-8")

    with pytest.raises(TdaiConfigError):
        write_config_template(config_path=cfg_path, env_path=env_path)
