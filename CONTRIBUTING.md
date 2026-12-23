# Contributing

Thanks for contributing to `tdai-memory-kit`!

## Principles

1. **CLI-first & zero bloat:** Keep the core package (`src/tdai_memory_kit/`) on Python standard library only. Optional integrations belong in extras (like `[mcp]`).
2. **Honest API contracts:** Mark endpoints without a public OpenAPI schema as `experimental` in `contracts.py` and keep them behind explicit opt-in.
3. **Fail fast:** Never hide unreachable servers, 401/403 auth mismatches, or malformed responses behind empty fallback returns.
4. **No secrets or real tenant IDs:** Use placeholders (`team-example`, `agt-example`, `usr-example`) in tests, docs, and examples.

## Local Development

```bash
uv venv
uv pip install -e ".[dev]"
ruff check src tests
ruff format --check src tests
pytest
```

## Pull Requests

- Keep changes focused and covered by tests in `tests/`.
- Run `ruff check`, `ruff format --check`, and `pytest` before opening a PR.
- Include the target MemoryCore version if you change endpoint payloads or response parsing.
