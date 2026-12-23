"""Fail-fast HTTP client for TencentDB Agent Memory (MemoryCore + MemoryKnowledge).

Implements the v3 RPC-over-POST contract using Python stdlib only.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .config import TdaiConfig
from .contracts import ServicePlane, utc_iso_ms, validate_utc_iso_ms
from .errors import (
    TdaiApiError,
    TdaiAuthError,
    TdaiConfigError,
    TdaiConnectionError,
    TdaiExperimentalDisabledError,
    TdaiValidationError,
)


def _extract_data(payload: Any, endpoint: str) -> Any:
    """Validate RPC envelope when 'code' is present and return payload['data'] or payload."""
    if not isinstance(payload, dict):
        return payload
    code = payload.get("code")
    if code is not None and code != 0:
        msg = payload.get("message") or payload.get("error") or f"RPC error code={code}"
        raise TdaiApiError(str(msg), rpc_code=code, endpoint=endpoint, body=payload)
    if "data" in payload:
        return payload["data"]
    return payload


class TdaiClient:
    """Thin, strict client enforcing three-layer auth and tenancy isolation."""

    def __init__(self, config: TdaiConfig) -> None:
        self.config = config

    def _headers(self, plane: ServicePlane) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "x-tdai-service-id": self.config.service_id,
        }
        if plane in {"core", "meta"}:
            # Never put user_key in Authorization — that triggers 401 missing_user_key.
            if self.config.gateway_api_key:
                headers["Authorization"] = f"Bearer {self.config.gateway_api_key}"
            if plane == "meta":
                if not self.config.user_key:
                    raise TdaiConfigError(
                        "TDAI_USER_KEY is required for /v3/meta/* management plane calls."
                    )
                headers["x-tdai-user-key"] = self.config.user_key
        elif plane == "knowledge" and self.config.knowledge_api_key:
            headers["Authorization"] = f"Bearer {self.config.knowledge_api_key}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        plane: ServicePlane = "core",
        body: dict[str, Any] | None = None,
    ) -> Any:
        base = (
            self.config.normalized_knowledge_url()
            if plane == "knowledge"
            else self.config.normalized_core_url()
        )
        url = f"{base}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            headers=self._headers(plane),
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            parsed: Any
            try:
                parsed = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                parsed = raw
            detail = (
                parsed.get("message") or parsed.get("error")
                if isinstance(parsed, dict)
                else raw[:300]
            ) or exc.reason
            err_cls = TdaiAuthError if exc.code in (401, 403) else TdaiApiError
            raise err_cls(
                f"HTTP {exc.code} on {path}: {detail}",
                status_code=exc.code,
                endpoint=path,
                body=parsed,
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TdaiConnectionError(f"Failed to reach {url}: {exc}") from exc

        if not raw.strip():
            return {}
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise TdaiApiError(
                f"Non-JSON response from {path}: {raw[:200]}",
                endpoint=path,
                body=raw,
            ) from exc
        return _extract_data(payload, path)

    # ------------------------------------------------------------------ Health
    def health(self) -> Any:
        """Check MemoryCore liveness (/health)."""
        return self._request("GET", "/health", plane="core")

    # --------------------------------------------------------- Management plane
    def list_teams(self) -> list[dict[str, Any]]:
        """List accessible teams via /v3/meta/team/list (user_key sent in header and body)."""
        if not self.config.user_key:
            raise TdaiConfigError("TDAI_USER_KEY is required for meta/team/list.")
        data = self._request(
            "POST",
            "/v3/meta/team/list",
            plane="meta",
            body={"user_key": self.config.user_key},
        )
        return _as_list(data, "teams", "items")

    def list_agents(self, team_id: str | None = None) -> list[dict[str, Any]]:
        """List agents belonging to a team via /v3/meta/agent/list."""
        tid = team_id or self.config.team_id
        if not tid:
            raise TdaiConfigError("team_id is required for meta/agent/list.")
        data = self._request(
            "POST",
            "/v3/meta/agent/list",
            plane="meta",
            body={"team_id": tid},
        )
        return _as_list(data, "agents", "items")

    def get_agent(self, agent_id: str | None = None) -> dict[str, Any]:
        """Fetch a single agent record via /v3/meta/agent/get."""
        aid = agent_id or self.config.agent_id
        if not aid:
            raise TdaiConfigError("agent_id is required for meta/agent/get.")
        data = self._request(
            "POST",
            "/v3/meta/agent/get",
            plane="meta",
            body={"agent_id": aid},
        )
        return data if isinstance(data, dict) else {"result": data}

    # ------------------------------------------------------------- L0 data plane
    def add_conversation(
        self,
        *,
        session_id: str,
        messages: list[dict[str, Any]],
    ) -> Any:
        """Append L0 messages after validating strict UTC ISO millisecond timestamps."""
        if not session_id:
            raise TdaiValidationError("session_id must be non-empty.")
        if not messages:
            raise TdaiValidationError("messages must contain at least one entry.")

        normalized_messages: list[dict[str, Any]] = []
        for idx, msg in enumerate(messages):
            role = msg.get("role")
            content = msg.get("content")
            if role not in {"user", "assistant", "system", "tool"}:
                raise TdaiValidationError(
                    f"messages[{idx}].role={role!r} invalid; expected user/assistant/system/tool."
                )
            if not isinstance(content, str) or not content.strip():
                raise TdaiValidationError(f"messages[{idx}].content must be a non-empty string.")
            ts = msg.get("timestamp")
            validated_ts = utc_iso_ms() if ts is None else validate_utc_iso_ms(ts)
            normalized_messages.append(
                {"role": role, "content": content, "timestamp": validated_ts}
            )

        body = {
            **self.config.tenancy_body(),
            "session_id": session_id,
            "messages": normalized_messages,
        }
        return self._request("POST", "/v3/conversation/add", plane="core", body=body)

    def search_conversations(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Search L0 transcripts (/v3/conversation/search returns data.messages[])."""
        body = {**self.config.tenancy_body(), "query": query, "limit": limit}
        data = self._request("POST", "/v3/conversation/search", plane="core", body=body)
        # Note: L0 uses data.messages[], not data.items[].
        return _as_list(data, "messages", "items")

    def count_conversations(
        self,
        *,
        session_id: str | None = None,
        time_start: str | None = None,
        time_end: str | None = None,
    ) -> dict[str, Any]:
        """Count L0 conversation records (/v3/conversation/count)."""
        body: dict[str, Any] = self.config.tenancy_body()
        if session_id:
            body["session_id"] = session_id
        if time_start:
            body["time_start"] = validate_utc_iso_ms(time_start)
        if time_end:
            body["time_end"] = validate_utc_iso_ms(time_end)
        data = self._request("POST", "/v3/conversation/count", plane="core", body=body)
        return data if isinstance(data, dict) else {"total": data}

    def delete_conversations(
        self,
        *,
        session_ids: list[str] | None = None,
        message_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Batch delete L0 conversations by session_ids (<=100) or message_ids (<=5000)."""
        if not session_ids and not message_ids:
            raise TdaiValidationError("Provide session_ids and/or message_ids to delete.")
        if session_ids and len(session_ids) > 100:
            raise TdaiValidationError("session_ids supports at most 100 items per call.")
        if message_ids and len(message_ids) > 5000:
            raise TdaiValidationError("message_ids supports at most 5000 items per call.")
        body: dict[str, Any] = self.config.tenancy_body()
        if session_ids:
            body["session_ids"] = session_ids
        if message_ids:
            body["message_ids"] = message_ids
        data = self._request("POST", "/v3/conversation/delete", plane="core", body=body)
        return data if isinstance(data, dict) else {"result": data}

    # --------------------------------------------------------- L1 / L2 / L3 plane
    def search_memories(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Search L1 structured memories (/v3/atomic/search returns data.items[])."""
        body = {**self.config.tenancy_body(), "query": query, "limit": limit}
        data = self._request("POST", "/v3/atomic/search", plane="core", body=body)
        return _as_list(data, "items")

    def list_scenes(self) -> list[Any]:
        """List L2 scenario blocks (/v3/scenario/ls)."""
        data = self._request(
            "POST", "/v3/scenario/ls", plane="core", body=self.config.tenancy_body()
        )
        return _as_list(data, "items", "scenes", "files", "paths")

    def read_scene(self, path: str) -> dict[str, Any]:
        """Read a single L2 scenario block using 'path' (not 'scene_id')."""
        if not path:
            raise TdaiValidationError("path must be non-empty.")
        body = {**self.config.tenancy_body(), "path": path}
        data = self._request("POST", "/v3/scenario/read", plane="core", body=body)
        return data if isinstance(data, dict) else {"content": data}

    def read_core(self) -> dict[str, Any]:
        """Read L3 persona/doctrine (/v3/core/read). content=None before synthesis is normal."""
        data = self._request("POST", "/v3/core/read", plane="core", body=self.config.tenancy_body())
        return data if isinstance(data, dict) else {"content": data}

    # ------------------------------------------------------------ Knowledge plane
    def list_knowledge(
        self,
        *,
        asset_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List knowledge assets via Core (/v3/knowledge/list)."""
        if not self.config.team_id:
            raise TdaiConfigError("team_id is required for knowledge/list.")
        body: dict[str, Any] = {
            "team_id": self.config.team_id,
            "pagination": {"limit": limit, "offset": offset},
        }
        if asset_type:
            body["type"] = asset_type
        data = self._request("POST", "/v3/knowledge/list", plane="core", body=body)
        return _as_list(data, "items", "knowledge", "assets")

    def list_wikis(self, *, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        """List LLM-Wiki assets from MemoryKnowledge (/v3/wiki/list)."""
        if not self.config.team_id:
            raise TdaiConfigError("team_id is required for wiki/list.")
        body = {
            "service_id": self.config.service_id,
            "team_id": self.config.team_id,
            "limit": limit,
            "offset": offset,
        }
        data = self._request("POST", "/v3/wiki/list", plane="knowledge", body=body)
        return _as_list(data, "items", "wikis")

    def search_wiki(self, wiki_id: str, query: str, *, limit: int = 10) -> Any:
        """Search inside an LLM-Wiki asset (/v3/wiki/search)."""
        body = {"wiki_id": wiki_id, "query": query, "limit": limit}
        return self._request("POST", "/v3/wiki/search", plane="knowledge", body=body)

    def search_code_graph(
        self,
        code_graph_id: str,
        query: str,
        *,
        limit: int = 10,
    ) -> Any:
        """Search indexed symbols in a code graph (/v3/code-graph/search)."""
        body = {"code_graph_id": code_graph_id, "query": query, "limit": limit}
        return self._request("POST", "/v3/code-graph/search", plane="knowledge", body=body)

    def explore_code_graph(
        self,
        code_graph_id: str,
        query: str,
        *,
        max_files: int = 10,
    ) -> Any:
        """Explore call paths & dependencies in a code graph (/v3/code-graph/explore)."""
        body = {"code_graph_id": code_graph_id, "query": query, "maxFiles": max_files}
        return self._request("POST", "/v3/code-graph/explore", plane="knowledge", body=body)

    # --------------------------------------------------------- Experimental plane
    def search_skills(
        self,
        query: str,
        *,
        top_k: int = 5,
        mode: str = "hybrid",
        allow_experimental: bool = False,
    ) -> Any:
        """Search skills (/v3/skill/search). Requires explicit experimental opt-in."""
        if not (allow_experimental or self.config.enable_experimental):
            raise TdaiExperimentalDisabledError(
                "/v3/skill/search is experimental (no public OpenAPI schema yet). "
                "Pass --experimental or set TDAI_ENABLE_EXPERIMENTAL=1 to opt in."
            )
        body = {"query": query, "top_k": top_k, "mode": mode}
        return self._request("POST", "/v3/skill/search", plane="core", body=body)


def _as_list(data: Any, *keys: str) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in keys:
            val = data.get(key)
            if isinstance(val, list):
                return val
    return []
