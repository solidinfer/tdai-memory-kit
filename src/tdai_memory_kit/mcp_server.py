"""Optional thin MCP wrapper around TdaiClient for IDE/UI agents without shell access.

Install the optional extra to use:
  pip install "tdai-memory-kit[mcp]"
  # or
  uvx --from "tdai-memory-kit[mcp]" tdai-mem-mcp
"""

from __future__ import annotations

import json
import sys
from typing import Any

from .client import TdaiClient
from .config import load_config


def _to_json(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def build_server() -> Any:
    """Construct a FastMCP server wrapping the shared TdaiClient."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "Optional dependency 'mcp' is not installed. "
            "Install with: pip install 'tdai-memory-kit[mcp]'"
        ) from exc

    config = load_config()
    client = TdaiClient(config)
    mcp = FastMCP("tdai-memory-kit")

    @mcp.tool()
    def memory_search(query: str, layer: str = "l1", limit: int = 5) -> str:
        """Search TencentDB Agent Memory (layer: 'l1' distilled or 'l0' raw transcripts)."""
        if layer == "l0":
            return _to_json(client.search_conversations(query, limit=limit))
        return _to_json(client.search_memories(query, limit=limit))

    @mcp.tool()
    def memory_add(session_id: str, content: str, role: str = "user") -> str:
        """Append a single message to L0 conversation memory."""
        return _to_json(
            client.add_conversation(
                session_id=session_id,
                messages=[{"role": role, "content": content}],
            )
        )

    @mcp.tool()
    def scene_list() -> str:
        """List available L2 scenario blocks."""
        return _to_json(client.list_scenes())

    @mcp.tool()
    def scene_read(path: str) -> str:
        """Read a single L2 scenario block by path."""
        return _to_json(client.read_scene(path))

    @mcp.tool()
    def core_read() -> str:
        """Read L3 persona / doctrine."""
        return _to_json(client.read_core())

    @mcp.tool()
    def wiki_list(limit: int = 20, offset: int = 0) -> str:
        """List LLM-Wiki knowledge bases from MemoryKnowledge."""
        return _to_json(client.list_wikis(limit=limit, offset=offset))

    @mcp.tool()
    def wiki_search(wiki_id: str, query: str, limit: int = 10) -> str:
        """Search inside an LLM-Wiki knowledge base."""
        return _to_json(client.search_wiki(wiki_id, query, limit=limit))

    @mcp.tool()
    def code_graph_search(code_graph_id: str, query: str, limit: int = 10) -> str:
        """Search indexed symbols in a MemoryKnowledge code graph."""
        return _to_json(client.search_code_graph(code_graph_id, query, limit=limit))

    @mcp.tool()
    def code_graph_explore(code_graph_id: str, query: str, max_files: int = 10) -> str:
        """Explore call paths and impact boundaries in a code graph."""
        return _to_json(client.explore_code_graph(code_graph_id, query, max_files=max_files))

    if config.enable_experimental:

        @mcp.tool()
        def skill_search(query: str, top_k: int = 5, mode: str = "hybrid") -> str:
            """Experimental: search skills via /v3/skill/search (opt-in only)."""
            return _to_json(
                client.search_skills(query, top_k=top_k, mode=mode, allow_experimental=True)
            )

    return mcp


def main() -> None:
    try:
        server = build_server()
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    server.run()


if __name__ == "__main__":
    main()
