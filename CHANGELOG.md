# Changelog

All notable changes to `tdai-memory-kit` will be documented in this file.

## [Unreleased]

### Added
- `tdai-mem doctor` read-only `data_auth` (`/v3/conversation/count`) check to catch missing/invalid `TDAI_GATEWAY_API_KEY` Bearer auth even without `--probe`.
- `tdai-mem doctor` read-only `knowledge_auth` (`/v3/wiki/list`) check (`fail` on 401/error, `warn` when optional MemoryKnowledge is unreachable).

## [0.1.0] - 2026-12-23

### Added
- Zero-dependency Python core client (`TdaiClient`) targeting TencentDB Agent Memory `v2.0.4` `/v3/*` RPC endpoints.
- Strict three-layer auth handling (`Authorization: Bearer`, `x-tdai-service-id`, and `x-tdai-user-key` scoped to `/v3/meta/*`).
- UTC ISO 8601 millisecond timestamp generator and validator (`YYYY-MM-DDTHH:MM:SS.mmmZ`).
- `tdai-mem` CLI covering `init`, `doctor`, `contracts`, `add`, `search`, `count`, `delete`, `scene`, `core`, `meta`, `wiki`, `code-graph`, `skill` (experimental opt-in), `install`, and `hook`.
- Layered diagnostics (`tdai-mem doctor --probe`) checking config, masked secrets, `/health`, `/v3/meta/team/list`, agent binding, and optional live L0 round-trip probe with cleanup.
- Lightweight `SKILL.md` and Cursor rule installer (`tdai-mem install claude|codex|agents|hermes|cursor|generic`), plus incremental Claude Code `SessionStart`/`Stop` lifecycle hooks.
- Optional thin FastMCP wrapper (`tdai-mem-mcp`) via `tdai-memory-kit[mcp]`.
- GitHub Actions CI (`ruff check`, `ruff format --check`, `pytest` across Python 3.10–3.13).
