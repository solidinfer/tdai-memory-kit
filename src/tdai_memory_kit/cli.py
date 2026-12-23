"""Command-line interface for tdai-memory-kit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .client import TdaiClient
from .config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_CORE_URL,
    DEFAULT_ENV_PATH,
    DEFAULT_KNOWLEDGE_URL,
    DEFAULT_SERVICE_ID,
    load_config,
    write_config_template,
)
from .contracts import ENDPOINT_CONTRACTS, TARGET_CORE_VERSION
from .doctor import format_doctor_report, run_doctor
from .errors import TdaiError
from .hooks import handle_claude_session_start, handle_claude_stop
from .installer import apply_install, plan_install


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _add_connection_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", type=Path, help="Path to config.json")
    parser.add_argument("--env-file", type=Path, help="Path to .env file")
    parser.add_argument("--core-url", help="Override MemoryCore URL")
    parser.add_argument("--knowledge-url", help="Override MemoryKnowledge URL")
    parser.add_argument("--service-id", help="Override x-tdai-service-id")
    parser.add_argument("--team-id", help="Override team_id")
    parser.add_argument("--agent-id", help="Override agent_id")
    parser.add_argument("--user-id", help="Override user_id")
    parser.add_argument("--timeout", type=float, help="HTTP timeout in seconds")


def _build_config(args: argparse.Namespace) -> Any:
    overrides = {
        "core_url": getattr(args, "core_url", None),
        "knowledge_url": getattr(args, "knowledge_url", None),
        "service_id": getattr(args, "service_id", None),
        "team_id": getattr(args, "team_id", None),
        "agent_id": getattr(args, "agent_id", None),
        "user_id": getattr(args, "user_id", None),
        "timeout": getattr(args, "timeout", None),
    }
    return load_config(
        config_path=getattr(args, "config", None),
        env_path=getattr(args, "env_file", None),
        overrides=overrides,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tdai-mem",
        description="Unofficial CLI, agent skills, hooks, and optional MCP wrapper for "
        "TencentDB Agent Memory.",
    )
    parser.add_argument("--version", action="version", version=f"tdai-mem {__version__}")
    _add_connection_args(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Create config.json and .env template files")
    p_init.add_argument("--config-out", type=Path, default=DEFAULT_CONFIG_PATH)
    p_init.add_argument("--env-out", type=Path, default=DEFAULT_ENV_PATH)
    p_init.add_argument("--core-url", default=DEFAULT_CORE_URL)
    p_init.add_argument("--knowledge-url", default=DEFAULT_KNOWLEDGE_URL)
    p_init.add_argument("--service-id", default=DEFAULT_SERVICE_ID)
    p_init.add_argument("--team-id", default="")
    p_init.add_argument("--agent-id", default="")
    p_init.add_argument("--user-id", default="")
    p_init.add_argument("--force", action="store_true")

    # doctor
    p_doc = sub.add_parser("doctor", help="Run layered connectivity, auth, and probe checks")
    p_doc.add_argument("--probe", action="store_true", help="Run live L0 write/search/delete probe")
    p_doc.add_argument("--json", action="store_true", help="Output JSON report")

    # contracts
    p_con = sub.add_parser("contracts", help="Show pinned Core version and API stability matrix")
    p_con.add_argument("--json", action="store_true")

    # add
    p_add = sub.add_parser("add", help="Append an L0 conversation turn")
    p_add.add_argument("--session", required=True, help="Session ID")
    p_add.add_argument("--role", default="user", choices=("user", "assistant", "system", "tool"))
    p_add.add_argument("--content", help="Message content (or read from stdin if omitted)")
    p_add.add_argument(
        "--timestamp",
        help="Optional UTC ISO ms timestamp (YYYY-MM-DDTHH:MM:SS.mmmZ)",
    )

    # search
    p_search = sub.add_parser("search", help="Search L0 transcripts and/or L1 distilled memories")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("--layer", choices=("l0", "l1", "both"), default="l1")
    p_search.add_argument("--limit", type=int, default=5)

    # count
    p_count = sub.add_parser("count", help="Count L0 conversation records")
    p_count.add_argument("--session")
    p_count.add_argument("--time-start")
    p_count.add_argument("--time-end")

    # delete
    p_del = sub.add_parser("delete", help="Delete L0 messages or sessions")
    p_del.add_argument("--session-id", action="append", dest="session_ids")
    p_del.add_argument("--message-id", action="append", dest="message_ids")

    # scene
    p_scene = sub.add_parser("scene", help="Inspect L2 scenario blocks")
    scene_sub = p_scene.add_subparsers(dest="scene_cmd", required=True)
    scene_sub.add_parser("ls", help="List available L2 scenes")
    p_scene_read = scene_sub.add_parser("read", help="Read one L2 scene by path")
    p_scene_read.add_argument("path")

    # core
    p_core = sub.add_parser("core", help="Inspect L3 persona / doctrine")
    core_sub = p_core.add_subparsers(dest="core_cmd", required=True)
    core_sub.add_parser("read", help="Read L3 core doctrine")

    # meta
    p_meta = sub.add_parser("meta", help="Management plane discovery (/v3/meta/*)")
    meta_sub = p_meta.add_subparsers(dest="meta_cmd", required=True)
    meta_sub.add_parser("teams", help="List accessible teams")
    p_meta_agents = meta_sub.add_parser("agents", help="List agents in a team")
    p_meta_agents.add_argument("--team-id", dest="meta_team_id")
    p_meta_get = meta_sub.add_parser("agent-get", help="Get single agent details")
    p_meta_get.add_argument("--agent-id", dest="meta_agent_id")

    # wiki
    p_wiki = sub.add_parser("wiki", help="Query MemoryKnowledge LLM-Wiki assets")
    wiki_sub = p_wiki.add_subparsers(dest="wiki_cmd", required=True)
    p_wl = wiki_sub.add_parser("list", help="List wiki knowledge bases")
    p_wl.add_argument("--limit", type=int, default=20)
    p_wl.add_argument("--offset", type=int, default=0)
    p_ws = wiki_sub.add_parser("search", help="Search inside a wiki")
    p_ws.add_argument("--wiki-id", required=True)
    p_ws.add_argument("query")
    p_ws.add_argument("--limit", type=int, default=10)

    # code-graph
    p_cg = sub.add_parser("code-graph", help="Query MemoryKnowledge Code-Graph assets")
    cg_sub = p_cg.add_subparsers(dest="cg_cmd", required=True)
    p_cgl = cg_sub.add_parser("list", help="List registered code-graph knowledge assets")
    p_cgl.add_argument("--limit", type=int, default=50)
    p_cgl.add_argument("--offset", type=int, default=0)
    p_cgs = cg_sub.add_parser("search", help="Search symbols in a code graph")
    p_cgs.add_argument("--graph-id", required=True)
    p_cgs.add_argument("query")
    p_cgs.add_argument("--limit", type=int, default=10)
    p_cge = cg_sub.add_parser("explore", help="Explore call paths in a code graph")
    p_cge.add_argument("--graph-id", required=True)
    p_cge.add_argument("query")
    p_cge.add_argument("--max-files", type=int, default=10)

    # skill (experimental)
    p_sk = sub.add_parser("skill", help="Experimental skill store commands (opt-in)")
    sk_sub = p_sk.add_subparsers(dest="skill_cmd", required=True)
    p_sks = sk_sub.add_parser("search", help="Search skills (/v3/skill/search)")
    p_sks.add_argument("query")
    p_sks.add_argument("--top-k", type=int, default=5)
    p_sks.add_argument("--mode", default="hybrid")
    p_sks.add_argument("--experimental", action="store_true", help="Explicit opt-in required")

    # install
    p_inst = sub.add_parser("install", help="Install SKILL.md / rules / optional hooks")
    p_inst.add_argument(
        "agent",
        choices=("claude", "codex", "agents", "hermes", "cursor", "generic"),
    )
    p_inst.add_argument("--scope", choices=("user", "project"), default="project")
    p_inst.add_argument("--with-hooks", action="store_true", help="Also wire lifecycle hooks")
    p_inst.add_argument("--target", type=Path, help="Output path for 'generic' agent")
    p_inst.add_argument("--dry-run", action="store_true")
    p_inst.add_argument("--force", action="store_true")

    # hook
    p_hook = sub.add_parser("hook", help="Internal lifecycle hook handlers (reads JSON stdin)")
    hook_sub = p_hook.add_subparsers(dest="hook_cmd", required=True)
    hook_sub.add_parser("claude-start", help="Claude Code SessionStart recall handler")
    hook_sub.add_parser("claude-stop", help="Claude Code Stop incremental L0 capture handler")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            cfg_path, env_path = write_config_template(
                config_path=args.config_out,
                env_path=args.env_out,
                core_url=args.core_url,
                knowledge_url=args.knowledge_url,
                service_id=args.service_id,
                team_id=args.team_id,
                agent_id=args.agent_id,
                user_id=args.user_id,
                force=args.force,
            )
            print(f"Wrote config: {cfg_path}")
            print(f"Wrote secrets template (chmod 600): {env_path}")
            return 0

        if args.command == "contracts":
            rows = [
                {
                    "path": c.path,
                    "plane": c.plane,
                    "stability": c.stability,
                    "description": c.description,
                }
                for c in ENDPOINT_CONTRACTS
            ]
            if args.json:
                _print_json({"target_core_version": TARGET_CORE_VERSION, "endpoints": rows})
            else:
                print(f"Target Core version: {TARGET_CORE_VERSION}")
                for c in ENDPOINT_CONTRACTS:
                    print(f"  [{c.stability:<12}] [{c.plane:<9}] {c.path:<26} {c.description}")
            return 0

        if args.command == "install":
            actions = plan_install(
                args.agent,
                scope=args.scope,
                with_hooks=args.with_hooks,
                target=args.target,
            )
            for msg in apply_install(actions, dry_run=args.dry_run, force=args.force):
                print(msg)
            return 0

        config = _build_config(args)

        if args.command == "doctor":
            report = run_doctor(config, probe=args.probe)
            if args.json:
                _print_json(report.to_dict())
            else:
                print(format_doctor_report(report))
            return 0 if report.ok else 1

        if args.command == "hook":
            raw = sys.stdin.read().strip()
            payload = json.loads(raw) if raw else {}
            if not isinstance(payload, dict):
                raise TdaiError("Hook stdin payload must be a JSON object.")
            if args.hook_cmd == "claude-start":
                out = handle_claude_session_start(payload, config)
                if out:
                    print(out, end="")
                return 0
            result = handle_claude_stop(payload, config)
            print(json.dumps(result), file=sys.stderr)
            return 0

        client = TdaiClient(config)

        if args.command == "add":
            content = args.content if args.content is not None else sys.stdin.read().strip()
            msg: dict[str, Any] = {"role": args.role, "content": content}
            if args.timestamp:
                msg["timestamp"] = args.timestamp
            _print_json(client.add_conversation(session_id=args.session, messages=[msg]))
            return 0

        if args.command == "search":
            if args.layer == "l0":
                _print_json(client.search_conversations(args.query, limit=args.limit))
            elif args.layer == "l1":
                _print_json(client.search_memories(args.query, limit=args.limit))
            else:
                _print_json(
                    {
                        "l1": client.search_memories(args.query, limit=args.limit),
                        "l0": client.search_conversations(args.query, limit=args.limit),
                    }
                )
            return 0

        if args.command == "count":
            _print_json(
                client.count_conversations(
                    session_id=args.session,
                    time_start=args.time_start,
                    time_end=args.time_end,
                )
            )
            return 0

        if args.command == "delete":
            _print_json(
                client.delete_conversations(
                    session_ids=args.session_ids,
                    message_ids=args.message_ids,
                )
            )
            return 0

        if args.command == "scene":
            if args.scene_cmd == "ls":
                _print_json(client.list_scenes())
            else:
                _print_json(client.read_scene(args.path))
            return 0

        if args.command == "core":
            _print_json(client.read_core())
            return 0

        if args.command == "meta":
            if args.meta_cmd == "teams":
                _print_json(client.list_teams())
            elif args.meta_cmd == "agents":
                _print_json(client.list_agents(args.meta_team_id))
            else:
                _print_json(client.get_agent(args.meta_agent_id))
            return 0

        if args.command == "wiki":
            if args.wiki_cmd == "list":
                _print_json(client.list_wikis(limit=args.limit, offset=args.offset))
            else:
                _print_json(client.search_wiki(args.wiki_id, args.query, limit=args.limit))
            return 0

        if args.command == "code-graph":
            if args.cg_cmd == "list":
                _print_json(
                    client.list_knowledge(
                        asset_type="code-graph", limit=args.limit, offset=args.offset
                    )
                )
            elif args.cg_cmd == "search":
                _print_json(client.search_code_graph(args.graph_id, args.query, limit=args.limit))
            else:
                _print_json(
                    client.explore_code_graph(args.graph_id, args.query, max_files=args.max_files)
                )
            return 0

        if args.command == "skill":
            _print_json(
                client.search_skills(
                    args.query,
                    top_k=args.top_k,
                    mode=args.mode,
                    allow_experimental=args.experimental,
                )
            )
            return 0

    except TdaiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"error: invalid JSON input: {exc}", file=sys.stderr)
        return 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
