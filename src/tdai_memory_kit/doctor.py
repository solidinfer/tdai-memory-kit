"""Layered diagnostics for TencentDB Agent Memory integrations.

Checks are ordered from cheapest local checks to live verification so failures
surface at the exact broken layer instead of hiding behind 'health: ok':

  1. config         -> URLs, service_id, tenancy fields present
  2. secrets        -> auth key presence (never prints raw values)
  3. health         -> MemoryCore /health liveness
  4. meta_auth      -> /v3/meta/team/list authenticates user_key honestly
  5. agent_binding  -> configured agent_id exists inside configured team_id
  6. data_auth      -> read-only /v3/conversation/count catches gateway Bearer 401
  7. knowledge_auth -> read-only /v3/wiki/list checks optional MemoryKnowledge key
  8. probe (opt)    -> real L0 round-trip: add unique marker -> search -> cleanup
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from typing import Literal

from .client import TdaiClient
from .config import TdaiConfig, mask_secret
from .contracts import TARGET_CORE_VERSION, utc_iso_ms
from .errors import TdaiAuthError, TdaiConnectionError, TdaiError

CheckStatus = Literal["pass", "warn", "fail", "skip"]


@dataclass(frozen=True)
class CheckResult:
    layer: str
    status: CheckStatus
    detail: str


@dataclass(frozen=True)
class DoctorReport:
    target_core_version: str
    checks: list[CheckResult]

    @property
    def ok(self) -> bool:
        return all(c.status != "fail" for c in self.checks)

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "target_core_version": self.target_core_version,
            "checks": [asdict(c) for c in self.checks],
        }


def run_doctor(config: TdaiConfig, *, probe: bool = False) -> DoctorReport:
    """Execute layered verification and return a structured report."""
    checks: list[CheckResult] = []
    client = TdaiClient(config)

    # 1. Config completeness
    missing_tenancy = [
        name
        for name, val in (
            ("team_id", config.team_id),
            ("agent_id", config.agent_id),
            ("user_id", config.user_id),
        )
        if not val
    ]
    if missing_tenancy:
        checks.append(
            CheckResult(
                "config",
                "fail",
                f"Missing tenancy field(s): {', '.join(missing_tenancy)} "
                f"(source={config.config_source})",
            )
        )
    else:
        checks.append(
            CheckResult(
                "config",
                "pass",
                f"core={config.normalized_core_url()} "
                f"knowledge={config.normalized_knowledge_url()} "
                f"service_id={config.service_id} team={config.team_id} agent={config.agent_id}",
            )
        )

    # 2. Secrets presence (masked)
    if not config.user_key:
        checks.append(
            CheckResult(
                "secrets",
                "warn",
                f"TDAI_USER_KEY unset (meta auth & agent binding cannot run); "
                f"gateway={mask_secret(config.gateway_api_key)} "
                f"knowledge={mask_secret(config.knowledge_api_key)}",
            )
        )
    else:
        checks.append(
            CheckResult(
                "secrets",
                "pass",
                f"gateway={mask_secret(config.gateway_api_key)} "
                f"user_key={mask_secret(config.user_key)} "
                f"knowledge={mask_secret(config.knowledge_api_key)}",
            )
        )

    # 3. Core liveness (/health)
    health_ok = False
    try:
        client.health()
        health_ok = True
        checks.append(CheckResult("health", "pass", f"{config.normalized_core_url()}/health OK"))
    except TdaiError as exc:
        checks.append(CheckResult("health", "fail", str(exc)))

    # 4. Management-plane auth (/v3/meta/team/list)
    meta_ok = False
    if not health_ok:
        checks.append(CheckResult("meta_auth", "skip", "Skipped because health check failed"))
    elif not config.user_key:
        checks.append(CheckResult("meta_auth", "skip", "Skipped because TDAI_USER_KEY is unset"))
    else:
        try:
            teams = client.list_teams()
            meta_ok = True
            checks.append(
                CheckResult("meta_auth", "pass", f"Authenticated ({len(teams)} team(s) visible)")
            )
        except TdaiError as exc:
            checks.append(CheckResult("meta_auth", "fail", str(exc)))

    # 5. Agent binding inside team
    if not meta_ok:
        checks.append(
            CheckResult("agent_binding", "skip", "Skipped because meta_auth did not pass")
        )
    elif not config.team_id or not config.agent_id:
        checks.append(
            CheckResult("agent_binding", "skip", "Skipped because team_id/agent_id is unset")
        )
    else:
        try:
            agents = client.list_agents(config.team_id)
            agent_ids = {
                str(a.get("agent_id") or a.get("id") or "") for a in agents if isinstance(a, dict)
            }
            if config.agent_id in agent_ids:
                checks.append(
                    CheckResult(
                        "agent_binding",
                        "pass",
                        f"Agent {config.agent_id} verified in team {config.team_id}",
                    )
                )
            else:
                checks.append(
                    CheckResult(
                        "agent_binding",
                        "fail",
                        f"Agent {config.agent_id} not found in team {config.team_id} "
                        f"({len(agent_ids)} agent(s) returned)",
                    )
                )
        except TdaiError as exc:
            checks.append(CheckResult("agent_binding", "fail", str(exc)))

    # 6. Read-only data-plane auth check (/v3/conversation/count)
    data_ok = False
    if not health_ok or missing_tenancy:
        checks.append(
            CheckResult("data_auth", "skip", "Skipped because config or health check failed")
        )
    else:
        try:
            count_info = client.count_conversations()
            data_ok = True
            total = count_info.get("total", count_info.get("count", "ok"))
            checks.append(
                CheckResult(
                    "data_auth",
                    "pass",
                    f"Data plane authorized (/v3/conversation/count total={total})",
                )
            )
        except TdaiError as exc:
            checks.append(CheckResult("data_auth", "fail", str(exc)))

    # 7. Read-only MemoryKnowledge check (/v3/wiki/list)
    if not config.team_id:
        checks.append(CheckResult("knowledge_auth", "skip", "Skipped because team_id is unset"))
    else:
        try:
            wikis = client.list_wikis(limit=1)
            checks.append(
                CheckResult(
                    "knowledge_auth",
                    "pass",
                    f"MemoryKnowledge authorized ({len(wikis)} wiki(s) returned on sample page)",
                )
            )
        except TdaiAuthError as exc:
            checks.append(CheckResult("knowledge_auth", "fail", str(exc)))
        except TdaiConnectionError as exc:
            checks.append(
                CheckResult(
                    "knowledge_auth",
                    "warn",
                    f"MemoryKnowledge unreachable (optional service): {exc}",
                )
            )
        except TdaiError as exc:
            checks.append(CheckResult("knowledge_auth", "fail", str(exc)))

    # 8. Optional live L0 round-trip probe (add -> search -> delete)
    if not probe:
        checks.append(CheckResult("probe", "skip", "Pass --probe to run live L0 round-trip test"))
    elif not health_ok or missing_tenancy or not data_ok:
        checks.append(
            CheckResult(
                "probe",
                "skip",
                "Skipped because config, health, or data_auth check failed",
            )
        )
    else:
        token = uuid.uuid4().hex[:10].upper()
        marker = f"TDAI-DOCTOR-PROBE-{token}"
        session_id = f"tdai-doctor-{token.lower()}"
        cleanup_note = ""
        try:
            client.add_conversation(
                session_id=session_id,
                messages=[{"role": "user", "content": marker, "timestamp": utc_iso_ms()}],
            )
            results = client.search_conversations(marker, limit=5)
            found = any(marker in str(item.get("content", "")) for item in results)
            try:
                deleted = client.delete_conversations(session_ids=[session_id])
                cleanup_note = f"; cleanup={deleted}"
            except TdaiError as del_exc:
                cleanup_note = f"; cleanup_warning={del_exc}"
            if found:
                checks.append(
                    CheckResult("probe", "pass", f"L0 round-trip verified ({marker}){cleanup_note}")
                )
            else:
                checks.append(
                    CheckResult(
                        "probe",
                        "fail",
                        f"Marker written but not returned by conversation/search "
                        f"({marker}){cleanup_note}",
                    )
                )
        except TdaiError as exc:
            checks.append(CheckResult("probe", "fail", str(exc)))

    return DoctorReport(target_core_version=TARGET_CORE_VERSION, checks=checks)


def format_doctor_report(report: DoctorReport) -> str:
    """Render a concise human-readable diagnostic summary."""
    icons = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "skip": "SKIP"}
    lines = [f"tdai-mem doctor (target Core {report.target_core_version})"]
    for check in report.checks:
        lines.append(f"  [{icons[check.status]}] {check.layer:<14} {check.detail}")
    lines.append(f"RESULT: {'OK' if report.ok else 'FAILED'}")
    return "\n".join(lines)
