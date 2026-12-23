# Troubleshooting

## 1. `401 missing_user_key` or `401 invalid_user_key`
- **Never** send `sk-mem-...` inside `Authorization: Bearer`. That header is only for the optional gateway API key (`TDAI_GATEWAY_API_KEY`).
- Put `sk-mem-...` in `TDAI_USER_KEY` — `tdai-mem` sends it via `x-tdai-user-key` exclusively on `/v3/meta/*`.
- User keys are scoped per MemoryCore instance. Data-plane routes may still return HTTP 200 with the wrong key, so always trust `tdai-mem doctor` (`meta_auth` + `agent_binding`).

## 2. `400 messages.0.timestamp: Invalid ISO datetime`
- MemoryCore `>= v2.0.3` rejects timezone offsets like `+07:00` and second-only timestamps.
- Required format: `YYYY-MM-DDTHH:MM:SS.mmmZ` (UTC with milliseconds and trailing `Z`).
- `tdai-mem` generates and validates this format automatically via `contracts.utc_iso_ms()` and `validate_utc_iso_ms()`.

## 3. L0 search returns empty right after writing
- Verify `team_id`, `agent_id`, and `user_id` match identically across write and read calls.
- Remember that `/v3/conversation/search` returns `data.messages[]` (not `data.items[]`).
- Run `tdai-mem doctor --probe` to test a unique marker round-trip with automatic cleanup.

## 4. L1 / L2 memory is empty even though L0 has data
- Extraction in MemoryCore is **asynchronous** (typically triggered after N turns or idle timeout).
- If `embeddingService` is disabled on your deployment, search falls back to FTS keyword matching rather than semantic similarity — try exact terms.
- Check `promptMode` in your gateway config (`code` mode intentionally skips casual chat).

## 5. `401` on `wiki` or `code-graph` commands
- Knowledge Service (`MemoryKnowledge`, default port `8424`) uses its own service key (`TDAI_KNOWLEDGE_API_KEY`).
- Confirm you copied the exact key matching the target instance (not a key from a different local/staging instance).

## 6. `/v3/skill/search` fails with experimental disabled error
- `/v3/skill/search` does not have a public OpenAPI schema yet and is gated behind explicit opt-in to prevent silent contract drift.
- Pass `--experimental` on the CLI or set `TDAI_ENABLE_EXPERIMENTAL=1`.
