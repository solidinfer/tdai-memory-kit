# tdai-memory-kit

**Unofficial CLI-first toolkit, agent skills, lifecycle hooks, and optional MCP wrapper for [TencentDB Agent Memory](https://github.com/TencentCloud/TencentDB-Agent-Memory).**

Built and maintained by **[SolidInfer](https://solidinfer.com)**.

> **Disclaimer:** `tdai-memory-kit` is an independent, unofficial community project. It is not affiliated with, endorsed by, or sponsored by Tencent or Tencent Cloud. TencentDB Agent Memory is MIT-licensed; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

---

## Why CLI + Skills + Hooks Instead of MCP-Only?

For persistent agent memory, two different needs exist:

1. **On-demand recall & lookup** (L0/L1/L2/L3 memory, LLM-Wiki, Code-Graph)
   - Loading 8–10 tool schemas into every turn via MCP bloats the context window.
   - A tiny zero-dependency CLI (`tdai-mem`) paired with a lightweight `SKILL.md` keeps context lean and works across Claude Code, Codex, Hermes, Cursor, and any shell-capable agent.
2. **Automatic recall & L0 capture** (`SessionStart` / `Stop`)
   - Standard MCP has no lifecycle hooks.
   - Thin agent-native hooks capture incremental turns to L0 and inject concise L2/L3 context at session start.

Still using an IDE or UI agent without shell access? Install the optional thin wrapper: `pip install "tdai-memory-kit[mcp]"` (`tdai-mem-mcp`).

---

## Architecture

```mermaid
flowchart LR
    subgraph Agents["AI Agents"]
        CC["Claude Code<br/>(SKILL.md + Hooks)"]
        CX["Codex / .agents<br/>(SKILL.md)"]
        HM["Hermes Agent<br/>(SKILL.md)"]
        CR["Cursor / UI Agents<br/>(.mdc rule or optional MCP)"]
    end

    CLI["tdai-mem<br/>(Zero-dep Python Core + Layered Doctor)"]
    MCP["tdai-mem-mcp<br/>(Optional thin FastMCP wrapper)"]

    subgraph TDAI["TencentDB Agent Memory (v2.0.4)"]
        Core["MemoryCore :8420<br/>L0 / L1 / L2 / L3 + /v3/meta/*"]
        KG["MemoryKnowledge :8424<br/>LLM-Wiki + Code-Graph"]
    end

    CC --> CLI
    CX --> CLI
    HM --> CLI
    CR -. "shell" .-> CLI
    CR -. "optional" .-> MCP
    MCP --> CLI
    CLI -->|"Authorization: Bearer + x-tdai-service-id<br/>(+ x-tdai-user-key on /v3/meta/*)"| Core
    CLI -->|"Authorization: Bearer + x-tdai-service-id"| KG
```

---

## 5-Minute Quickstart

Requires **Python 3.10+** and a running TencentDB Agent Memory stack (`MemoryCore` `:8420`, optionally `MemoryKnowledge` `:8424`).

### 1. Install

```bash
# With uv (recommended)
uv tool install "git+https://github.com/solidinfer/tdai-memory-kit.git"

# Or from a local checkout
pip install -e .
```

Optional MCP extra:

```bash
pip install -e ".[mcp]"
```

### 2. Initialize config (secrets stay separate with `chmod 600`)

```bash
tdai-mem init \
  --core-url http://127.0.0.1:8420 \
  --knowledge-url http://127.0.0.1:8424 \
  --team-id team-example \
  --agent-id agt-example \
  --user-id usr-example
```

Edit `~/.config/tdai-memory-kit/.env` and set your keys:
- `TDAI_GATEWAY_API_KEY` *(optional if Core runs without gateway auth)*
- `TDAI_USER_KEY` *(required for `/v3/meta/*` management plane)*
- `TDAI_KNOWLEDGE_API_KEY` *(required for `wiki` and `code-graph`)*

> **Important:** Never put `TDAI_USER_KEY` (`sk-mem-...`) into `TDAI_GATEWAY_API_KEY` (`Authorization: Bearer`). `/v3/meta/*` expects `x-tdai-user-key`.

### 3. Verify every layer with `tdai-mem doctor`

Most integrations stop at `GET /health`. `tdai-mem doctor` verifies each layer in order and fails loudly on mismatch:

```bash
tdai-mem doctor --probe
```

Layers checked:
1. `config` — URLs, `service_id`, and tenancy triple (`team_id`, `agent_id`, `user_id`)
2. `secrets` — presence checks (values always masked)
3. `health` — `GET /health` liveness
4. `meta_auth` — `POST /v3/meta/team/list` validates `user_key` against the target instance
5. `agent_binding` — confirms `agent_id` actually belongs to `team_id`
6. `data_auth` — read-only `POST /v3/conversation/count` catches missing/invalid gateway Bearer auth
7. `knowledge_auth` — read-only `POST /v3/wiki/list` verifies MemoryKnowledge (`warn` if optional service is unreachable, `fail` on 401)
8. `probe` (`--probe`) — live L0 round-trip: write unique marker → search → delete

---

## Install Into Your AI Agent

```bash
# Claude Code: lightweight skill + optional SessionStart/Stop hooks
tdai-mem install claude --scope project --with-hooks --dry-run
tdai-mem install claude --scope project --with-hooks

# Codex / cross-agent .agents/skills standard
tdai-mem install codex --scope user

# Hermes Agent skill
tdai-mem install hermes --scope user

# Cursor rule (.cursor/rules/tdai-memory.mdc)
tdai-mem install cursor --scope project

# Any other agent (custom path)
tdai-mem install generic --target ./my-agent/SKILL.md
```

---

## Everyday CLI Commands

```bash
# Search distilled L1 memories or raw L0 transcripts
tdai-mem search "deployment checklist" --layer l1 --limit 5
tdai-mem search "deployment checklist" --layer l0 --limit 5

# Record an L0 turn (timestamp automatically formatted as UTC ISO ms 'Z')
tdai-mem add --session sess-001 --role user --content "Pin MemoryCore to v2.0.4."

# Count & delete L0 records
tdai-mem count --session sess-001
tdai-mem delete --session-id sess-001

# L2 scenarios & L3 persona/doctrine
tdai-mem scene ls
tdai-mem scene read "Deploy-Runbook.md"
tdai-mem core read

# Management plane discovery
tdai-mem meta teams
tdai-mem meta agents --team-id team-example

# MemoryKnowledge (LLM-Wiki & Code-Graph)
tdai-mem wiki list
tdai-mem wiki search --wiki-id wiki-example "architecture"
tdai-mem code-graph list
tdai-mem code-graph search --graph-id cg-example "TdaiClient"
tdai-mem code-graph explore --graph-id cg-example "doctor checks"

# Experimental endpoint (opt-in required)
tdai-mem skill search "deploy workflow" --experimental
```

---

## API Stability Matrix (Target Core `v2.0.4`)

Run `tdai-mem contracts` anytime to inspect the contract matrix:

| Plane | Endpoints | Stability | Notes |
| ----- | --------- | --------- | ----- |
| `core` | `/health`, `/v3/conversation/{add,search,count,delete}`, `/v3/atomic/search`, `/v3/scenario/{ls,read}`, `/v3/core/read`, `/v3/knowledge/list` | `stable` | Public v3 contracts; L0 uses `data.messages[]`, L1 uses `data.items[]`, L2 read uses `path` |
| `meta` | `/v3/meta/{team/list,agent/list,agent/get}` | `stable` | Requires `x-tdai-user-key` |
| `knowledge` | `/v3/wiki/{list,search}`, `/v3/code-graph/{search,explore}` | `stable` | Covered by `MemoryKnowledge/openapi.yaml` |
| `core` | `/v3/skill/search` | `experimental` | No public OpenAPI schema yet; requires `--experimental` or `TDAI_ENABLE_EXPERIMENTAL=1` |

---

## Development

```bash
uv venv
uv pip install -e ".[dev]"
ruff check src tests
ruff format --check src tests
pytest -v
```

See [`docs/troubleshooting.md`](docs/troubleshooting.md) for common integration pitfalls (401 auth layers, ISO millisecond timestamps, empty L1 extraction, and instance binding).

---

## Credits & Contact

- Maintained by **Fariz Al Mustaqim** ([farizai.my.id](https://farizai.my.id)) at **[SolidInfer](https://solidinfer.com)** — Applied AI, Enterprise RAG, Private LLM, and Agentic Systems.
- License: [MIT](LICENSE) — Upstream notice: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
