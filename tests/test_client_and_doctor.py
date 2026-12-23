"""End-to-end client, doctor, and CLI tests against an in-process mock HTTP server."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from tdai_memory_kit.cli import main as cli_main
from tdai_memory_kit.client import TdaiClient
from tdai_memory_kit.config import TdaiConfig
from tdai_memory_kit.doctor import format_doctor_report, run_doctor
from tdai_memory_kit.errors import (
    TdaiApiError,
    TdaiAuthError,
    TdaiExperimentalDisabledError,
)


class _MockTdaiState:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict[str, str], Any]] = []
        self.messages: list[dict[str, Any]] = []
        self.fail_meta_auth = False
        self.fail_data_auth = False
        self.valid_agents = ["agt-example"]
        self.expected_user_key = "sk-mem-test-key"
        self.expected_kg_key = "ks-svc-test-key"


def _start_mock_server(state: _MockTdaiState) -> tuple[HTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            state.requests.append(("GET", self.path, dict(self.headers.items()), None))
            if self.path == "/health":
                self._send(200, {"status": "ok"})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            body = json.loads(raw)
            headers = {k.lower(): v for k, v in self.headers.items()}
            state.requests.append(("POST", self.path, headers, body))

            if self.path.startswith("/v3/meta/"):
                if (
                    state.fail_meta_auth
                    or headers.get("x-tdai-user-key") != state.expected_user_key
                ):
                    self._send(401, {"error": "unauthorized: invalid_user_key"})
                    return
                if self.path == "/v3/meta/team/list":
                    self._send(200, {"code": 0, "data": {"teams": [{"team_id": "team-example"}]}})
                    return
                if self.path == "/v3/meta/agent/list":
                    self._send(
                        200,
                        {
                            "code": 0,
                            "data": {"agents": [{"agent_id": a} for a in state.valid_agents]},
                        },
                    )
                    return

            if self.path == "/v3/conversation/count":
                if state.fail_data_auth:
                    self._send(
                        401,
                        {
                            "error": (
                                "Missing or invalid Authorization header. "
                                "Expected: Bearer {api_key}"
                            )
                        },
                    )
                    return
                self._send(200, {"code": 0, "data": {"total": len(state.messages)}})
                return

            if self.path == "/v3/conversation/add":
                for msg in body["messages"]:
                    state.messages.append({**msg, "session_id": body["session_id"]})
                self._send(200, {"code": 0, "data": {"added": len(body["messages"])}})
                return

            if self.path == "/v3/conversation/search":
                q = body["query"]
                hits = [m for m in state.messages if q in m["content"]]
                self._send(200, {"code": 0, "data": {"messages": hits}})
                return

            if self.path == "/v3/conversation/delete":
                sids = set(body.get("session_ids") or [])
                before = len(state.messages)
                state.messages = [m for m in state.messages if m["session_id"] not in sids]
                self._send(
                    200,
                    {"code": 0, "data": {"deleted_count": before - len(state.messages)}},
                )
                return

            if self.path == "/v3/atomic/search":
                self._send(
                    200,
                    {
                        "code": 0,
                        "data": {"items": [{"type": "work_fact", "content": "Pin v2.0.4"}]},
                    },
                )
                return

            if self.path == "/v3/scenario/ls":
                self._send(200, {"code": 0, "data": {"items": [{"path": "Deploy.md"}]}})
                return

            if self.path == "/v3/scenario/read":
                if "path" not in body:
                    self._send(400, {"error": "missing path"})
                    return
                self._send(200, {"code": 0, "data": {"path": body["path"], "content": "# Deploy"}})
                return

            if self.path == "/v3/core/read":
                self._send(200, {"code": 0, "data": {"content": None}})
                return

            if self.path in {"/v3/wiki/list", "/v3/wiki/search", "/v3/code-graph/explore"}:
                if headers.get("authorization") != f"Bearer {state.expected_kg_key}":
                    self._send(401, {"error": "invalid knowledge key"})
                    return
                self._send(200, {"code": 0, "data": {"items": [{"id": "asset-1"}]}})
                return

            if self.path == "/v3/skill/search":
                self._send(200, {"code": 0, "data": {"items": [{"name": "demo-skill"}]}})
                return

            self._send(404, {"error": f"unknown route {self.path}"})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


def _make_config(url: str, **kwargs: Any) -> TdaiConfig:
    defaults: dict[str, Any] = {
        "core_url": url,
        "knowledge_url": url,
        "service_id": "default",
        "team_id": "team-example",
        "agent_id": "agt-example",
        "user_id": "usr-example",
        "gateway_api_key": "gw-kernel-key",
        "user_key": "sk-mem-test-key",
        "knowledge_api_key": "ks-svc-test-key",
    }
    defaults.update(kwargs)
    return TdaiConfig(**defaults)


def test_auth_headers_keep_user_key_out_of_authorization() -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    try:
        client = TdaiClient(_make_config(url))
        teams = client.list_teams()
        assert teams == [{"team_id": "team-example"}]

        _, path, headers, body = state.requests[-1]
        assert path == "/v3/meta/team/list"
        assert headers["authorization"] == "Bearer gw-kernel-key"
        assert headers["x-tdai-service-id"] == "default"
        assert headers["x-tdai-user-key"] == "sk-mem-test-key"
        assert body == {"user_key": "sk-mem-test-key"}
    finally:
        server.shutdown()


def test_l0_uses_messages_field_and_l1_uses_items_field() -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    try:
        client = TdaiClient(_make_config(url))
        client.add_conversation(
            session_id="sess-1",
            messages=[{"role": "user", "content": "hello solidinfer"}],
        )
        l0 = client.search_conversations("solidinfer")
        l1 = client.search_memories("v2.0.4")
        assert len(l0) == 1 and l0[0]["content"] == "hello solidinfer"
        assert l1 == [{"type": "work_fact", "content": "Pin v2.0.4"}]

        scene = client.read_scene("Deploy.md")
        assert scene["content"] == "# Deploy"
    finally:
        server.shutdown()


def test_experimental_skill_search_is_gated() -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    try:
        client = TdaiClient(_make_config(url, enable_experimental=False))
        with pytest.raises(TdaiExperimentalDisabledError):
            client.search_skills("deploy")

        items = client.search_skills("deploy", allow_experimental=True)
        assert items == {"items": [{"name": "demo-skill"}]}
    finally:
        server.shutdown()


def test_doctor_passes_with_live_probe_and_cleans_up() -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    try:
        report = run_doctor(_make_config(url), probe=True)
        assert report.ok is True
        assert state.messages == []  # marker cleaned up after probe
        text = format_doctor_report(report)
        assert "RESULT: OK" in text
        assert "sk-mem-test-key" not in text
    finally:
        server.shutdown()


def test_doctor_fails_on_invalid_meta_auth_even_when_health_is_ok() -> None:
    state = _MockTdaiState()
    state.fail_meta_auth = True
    server, url = _start_mock_server(state)
    try:
        report = run_doctor(_make_config(url), probe=False)
        assert report.ok is False
        by_layer = {c.layer: c.status for c in report.checks}
        assert by_layer["health"] == "pass"
        assert by_layer["meta_auth"] == "fail"
        assert by_layer["agent_binding"] == "skip"
    finally:
        server.shutdown()


def test_doctor_fails_when_agent_not_in_team() -> None:
    state = _MockTdaiState()
    state.valid_agents = ["agt-other"]
    server, url = _start_mock_server(state)
    try:
        report = run_doctor(_make_config(url))
        assert report.ok is False
        by_layer = {c.layer: c.status for c in report.checks}
        assert by_layer["agent_binding"] == "fail"
    finally:
        server.shutdown()


def test_doctor_fails_on_data_auth_401_and_skips_probe() -> None:
    state = _MockTdaiState()
    state.fail_data_auth = True
    server, url = _start_mock_server(state)
    try:
        report = run_doctor(_make_config(url), probe=True)
        assert report.ok is False
        by_layer = {c.layer: c.status for c in report.checks}
        assert by_layer["health"] == "pass"
        assert by_layer["meta_auth"] == "pass"
        assert by_layer["agent_binding"] == "pass"
        assert by_layer["data_auth"] == "fail"
        assert by_layer["knowledge_auth"] == "pass"
        assert by_layer["probe"] == "skip"
    finally:
        server.shutdown()


def test_doctor_knowledge_auth_fail_on_401_and_warn_when_unreachable() -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    try:
        bad_kg = run_doctor(_make_config(url, knowledge_api_key="wrong"))
        assert bad_kg.ok is False
        assert {c.layer: c.status for c in bad_kg.checks}["knowledge_auth"] == "fail"

        # Find an unused port cleanly by shutting down a temporary server
        tmp_srv = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        dead_port = tmp_srv.server_address[1]
        tmp_srv.server_close()

        down_kg = run_doctor(_make_config(url, knowledge_url=f"http://127.0.0.1:{dead_port}"))
        assert down_kg.ok is True
        assert {c.layer: c.status for c in down_kg.checks}["knowledge_auth"] == "warn"
    finally:
        server.shutdown()


def test_cli_doctor_exit_code_and_contracts_command(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    monkeypatch.setenv("TDAI_KNOWLEDGE_API_KEY", "ks-svc-test-key")
    try:
        code = cli_main(
            [
                "--core-url",
                url,
                "--knowledge-url",
                url,
                "--team-id",
                "team-example",
                "--agent-id",
                "agt-example",
                "--user-id",
                "usr-example",
                "doctor",
                "--json",
            ]
        )
        assert code == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["ok"] is True

        assert cli_main(["contracts", "--json"]) == 0
        contracts = json.loads(capsys.readouterr().out)
        assert contracts["target_core_version"] == "v2.0.4"
        assert any(e["stability"] == "experimental" for e in contracts["endpoints"])
    finally:
        server.shutdown()


def test_knowledge_auth_error_is_typed() -> None:
    state = _MockTdaiState()
    server, url = _start_mock_server(state)
    try:
        client = TdaiClient(_make_config(url, knowledge_api_key="wrong"))
        with pytest.raises(TdaiAuthError):
            client.list_wikis()
    finally:
        server.shutdown()


def test_non_zero_rpc_code_raises_api_error() -> None:
    class BadRpcHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            raw = json.dumps({"code": 4001, "message": "boom"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = HTTPServer(("127.0.0.1", 0), BadRpcHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        client = TdaiClient(_make_config(f"http://{host}:{port}"))
        with pytest.raises(TdaiApiError, match="boom"):
            client.read_core()
    finally:
        server.shutdown()
