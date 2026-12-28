"""UI-ready live demo orchestration reusing the real core engine and auth guard."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy.engine import Engine
from sqlalchemy import or_
from sqlmodel import Session, delete, select

from backend.agents.analyst_agent import AnalystAgent, analyze_csv
from backend.agents.base import BaseAgent
from backend.agents.llm import detect_prompt_injection, parse_agent_specs_from_text
from backend.agents.scout_agent import ScoutAgent, run_three_agent_audit
from backend.agents.verifier_agent import VerifierAgent
from backend.auth.guard import AuthGuardError, authenticate_agent_request
from backend.auth.verifier import IdentityVerifier
from backend.core import audit, canary, discovery, orchestrator, registry, trust
from backend.core.orchestrator import ContractError
from backend.core.trust import TrustRuleError
from backend.models import (
    ActionLedger,
    Agent,
    AuditEvent,
    ChannelMessage,
    ContractCreateRequest,
    ContractVerifyRequest,
    DiscoverRequest,
    Review,
    ReviewCreateRequest,
    TaskContract,
    UsedNonce,
)
from backend.social import event_bus


@dataclass
class LocalResponse:
    """Minimal httpx-compatible response object for in-process signed demo calls."""

    status_code: int
    data: Any

    def json(self) -> Any:
        return self.data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"Request failed ({self.status_code}): {self.data}")


class SignedCoreClient:
    """In-process client executing real auth_guard + core.* logic without HTTP recursion."""

    def __init__(self, engine: Engine, verifier: IdentityVerifier) -> None:
        self.engine = engine
        self.verifier = verifier

    @staticmethod
    def _dump(obj: Any) -> Any:
        if hasattr(obj, "model_dump"):
            return obj.model_dump(mode="json")
        if isinstance(obj, list):
            return [SignedCoreClient._dump(item) for item in obj]
        return obj

    def get(self, path: str, params: Optional[dict[str, Any]] = None) -> LocalResponse:
        params = params or {}
        with Session(self.engine) as session:
            if path == "/agents":
                return LocalResponse(200, self._dump(registry.list_agents(session)))
            if path.startswith("/agents/"):
                agent_id = path.split("/", 2)[2]
                try:
                    return LocalResponse(200, self._dump(registry.get_agent_detail(session, agent_id)))
                except LookupError as exc:
                    return LocalResponse(404, {"detail": {"code": "AGENT_NOT_FOUND", "message": str(exc)}})
            if path == "/channels":
                msgs = event_bus.list_messages(
                    session,
                    channel=params.get("channel"),
                    thread_id=params.get("thread_id"),
                )
                return LocalResponse(200, self._dump(msgs))
            if path == "/audit":
                events = audit.list_audit_events(
                    session,
                    agent_id=params.get("agent_id"),
                    contract_id=params.get("contract_id"),
                    action=params.get("action"),
                )
                return LocalResponse(200, self._dump(events))
        return LocalResponse(404, {"detail": {"code": "NOT_FOUND", "message": path}})

    def post(
        self,
        path: str,
        content: bytes = b"",
        headers: Optional[dict[str, str]] = None,
    ) -> LocalResponse:
        payload = json.loads(content.decode("utf-8")) if content else {}
        with Session(self.engine) as session:
            try:
                agent = authenticate_agent_request(
                    session=session,
                    verifier=self.verifier,
                    headers=headers or {},
                    raw_body=content,
                    path=path,
                )
            except AuthGuardError as exc:
                return LocalResponse(
                    exc.status_code, {"detail": {"code": exc.code, "message": exc.message}}
                )

            try:
                if path == "/discover":
                    res = discovery.discover_partner(session, DiscoverRequest(**payload))
                    return LocalResponse(200, self._dump(res))
                if path == "/contracts":
                    res = orchestrator.create_contract(
                        session, agent, ContractCreateRequest(**payload)
                    )
                    return LocalResponse(201, self._dump(res))
                if m := re.fullmatch(r"/contracts/([^/]+)/accept", path):
                    res = orchestrator.accept_contract(session, m.group(1), agent)
                    return LocalResponse(200, self._dump(res))
                if m := re.fullmatch(r"/contracts/([^/]+)/submit", path):
                    res = orchestrator.submit_contract(
                        session, m.group(1), agent, payload.get("output_payload", {})
                    )
                    return LocalResponse(200, self._dump(res))
                if m := re.fullmatch(r"/contracts/([^/]+)/verify", path):
                    res = orchestrator.verify_contract(
                        session, m.group(1), agent, ContractVerifyRequest(**payload)
                    )
                    return LocalResponse(200, self._dump(res))
                if path == "/reviews":
                    res = trust.submit_review(session, agent, ReviewCreateRequest(**payload))
                    return LocalResponse(200, self._dump(res))
            except ContractError as exc:
                return LocalResponse(
                    exc.status_code, {"detail": {"code": exc.code, "message": exc.message}}
                )
            except TrustRuleError as exc:
                return LocalResponse(
                    exc.status_code, {"detail": {"code": exc.code, "message": exc.message}}
                )

        return LocalResponse(404, {"detail": {"code": "NOT_FOUND", "message": path}})


def make_honest_worker_runner() -> Any:
    """Return a real CSV-computing runner attached to agent_analyst_01."""

    def _run(task: dict[str, Any]) -> dict[str, Any]:
        payload = task.get("input_payload", {})
        return analyze_csv(
            dataset_name=payload.get("dataset", "supermarket_Sales.csv"),
            amount_column=payload.get("amount_column", "Total"),
            anomaly_threshold=float(payload.get("anomaly_threshold", 900.0)),
        )

    return _run


class _FabricatingAnalystClient(BaseAgent):
    """Custom cheater worker that skips CSV math and submits fabricated numbers."""

    def execute_contract(self, contract: dict[str, Any]) -> dict[str, Any]:
        from backend.attacks.attack_bad_work import fabricate_bad_metrics

        cid = contract["id"]
        accept = self.post_signed(f"/contracts/{cid}/accept", {"worker_id": self.agent_id})
        accept.raise_for_status()
        submit = self.post_signed(
            f"/contracts/{cid}/submit",
            {"output_payload": fabricate_bad_metrics(contract.get("input_payload", {}))},
        )
        submit.raise_for_status()
        return submit.json()


def create_custom_demo_agent(app_state: Any, payload: Any) -> dict[str, Any]:
    """Register a custom agent with a real Ed25519 keypair (public key only in DB)."""
    import re
    from backend.attacks.attack_bad_work import fabricate_bad_metrics

    slug = re.sub(r"[^a-z0-9]+", "_", (payload.id or payload.name).lower()).strip("_")[:48]
    if not slug:
        raise ValueError("Agent name must contain at least one letter or digit.")

    with Session(app_state.engine) as session:
        agent_id = slug
        # Auto-suffix if an auto-generated ID already exists.
        if not payload.id:
            counter = 2
            while session.get(Agent, agent_id) is not None:
                agent_id = f"{slug}_{counter}"
                counter += 1

        agent, private_key = registry.register_agent(
            session=session,
            agent_id=agent_id,
            name=payload.name,
            owner_id=payload.owner_id,
            capabilities=payload.capabilities,
            permissions=payload.permissions,
            initial_trust=payload.initial_trust,
            is_seed_trusted=False,
        )
        if private_key is not None:
            app_state.custom_keys[agent.id] = private_key
        app_state.custom_behaviors[agent.id] = payload.behavior
        if "data_analysis" in agent.capabilities:
            if payload.behavior == "cheater":
                app_state.worker_runners[agent.id] = lambda task: fabricate_bad_metrics(
                    task.get("input_payload", {})
                )
            else:
                app_state.worker_runners[agent.id] = make_honest_worker_runner()

        public = registry.to_public(session, agent).model_dump(mode="json")

    return {"agent": public, "behavior": payload.behavior, "auth_scheme": "ed25519"}


def parse_custom_agent_specs(prompt: str) -> dict[str, Any]:
    """Translate plain English into safe, allowlisted agent specs via Groq (or fallback)."""
    return parse_agent_specs_from_text(prompt)


def run_live_teamwork(
    app_state: Any,
    *,
    amount_column: str = "Total",
    anomaly_threshold: float = 900.0,
    filters: Optional[dict[str, str]] = None,
    goal: Optional[str] = None,
    worker_id: Optional[str] = None,
    verifier_id: Optional[str] = None,
) -> dict[str, Any]:
    """Run a real 3-agent CSV audit directly against the live app DB.

    When worker_id / verifier_id are omitted, Scout discovers partners autonomously.
    When specified (e.g. Data Analyst 1 audited by Data Analyst 2), Scout delegates
    directly while still enforcing all Ed25519, permission, and separation-of-duties rules.
    """
    client = SignedCoreClient(app_state.engine, app_state.verifier)
    all_keys: dict[str, str] = {**app_state.seed_keys, **app_state.custom_keys}
    if "agent_scout_01" not in all_keys:
        raise ValueError("Seeded scout key missing; call POST /demo/reset.")

    scout = ScoutAgent("agent_scout_01", all_keys["agent_scout_01"], client)

    injection_hits = detect_prompt_injection(goal)
    if injection_hits:
        with Session(app_state.engine) as session:
            audit.record_audit(
                session=session,
                actor_id="prompt_guard",
                action="PROMPT_INJECTION_FLAGGED",
                target_id="agent_scout_01",
                reason=(
                    f"Prompt-injection patterns flagged in operator goal ({', '.join(injection_hits)}); "
                    "isolated as untrusted data — deterministic CSV verification unchanged."
                ),
                metadata={"hits": injection_hits},
            )
            event_bus.publish(
                session=session,
                channel="#security-alerts",
                sender_id="prompt_guard",
                content=(
                    f"PROMPT_INJECTION_FLAGGED: {', '.join(injection_hits)} inside task goal. "
                    "Deterministic verification remains enforced."
                ),
            )

    with Session(app_state.engine) as session:
        scout_agent = session.get(Agent, "agent_scout_01")
        if scout_agent is None or scout_agent.status.value != "ACTIVE":
            raise RuntimeError("agent_scout_01 is not ACTIVE; resume it or call POST /demo/reset.")

        # Explicit peer delegation path (e.g. Data Analyst 2 verifying Data Analyst 1).
        if worker_id or verifier_id:
            if not (worker_id and verifier_id):
                raise ValueError("Select both a worker and a verifier when delegating explicitly.")
            if worker_id == verifier_id:
                raise ValueError("Worker and verifier must be two different agents.")
            if worker_id not in all_keys or verifier_id not in all_keys:
                raise ValueError("Selected custom agent does not have a local signing key.")

            worker_row = session.get(Agent, worker_id)
            verifier_row = session.get(Agent, verifier_id)
            if worker_row is None or verifier_row is None:
                raise ValueError("Selected worker or verifier does not exist.")
            if worker_row.status.value != "ACTIVE" or verifier_row.status.value != "ACTIVE":
                raise RuntimeError("Both delegated agents must be ACTIVE.")
            if "verify:report" not in verifier_row.permissions:
                raise RuntimeError(
                    f"'{verifier_id}' does not have 'verify:report' permission (least-privilege block)."
                )
            if "submit:report" not in worker_row.permissions or "read:dataset" not in worker_row.permissions:
                raise RuntimeError(
                    f"'{worker_id}' lacks 'read:dataset' or 'submit:report' permission."
                )

            before_trust = {
                worker_id: round(worker_row.trust_score, 4),
                verifier_id: round(verifier_row.trust_score, 4),
                "agent_scout_01": round(scout_agent.trust_score, 4),
            }

            from backend.agents.llm import generate_scout_plan

            plan = generate_scout_plan("supermarket_Sales.csv", amount_column, anomaly_threshold, goal=goal)
            created_resp = scout.post_signed(
                "/contracts",
                {
                    "requester_id": "agent_scout_01",
                    "required_capability": "data_analysis",
                    "required_permissions": ["read:dataset", "submit:report"],
                    "input_payload": {
                        "dataset": "supermarket_Sales.csv",
                        "amount_column": amount_column,
                        "anomaly_threshold": anomaly_threshold,
                        "filters": filters or {},
                        "goal": goal,
                        "task_plan": plan.text,
                        "reasoning_mode": plan.reasoning_mode,
                        "llm_model": plan.model,
                        "llm_latency_ms": plan.latency_ms,
                    },
                    "worker_id": worker_id,
                    "verifier_id": verifier_id,
                },
            )
            created_resp.raise_for_status()
            contract = created_resp.json()

            worker_behavior = app_state.custom_behaviors.get(worker_id, "honest")
            worker_client: Any = (
                _FabricatingAnalystClient(worker_id, all_keys[worker_id], client)
                if worker_behavior == "cheater"
                else AnalystAgent(worker_id, all_keys[worker_id], client)
            )
            verifier_client = VerifierAgent(verifier_id, all_keys[verifier_id], client)

            submitted = worker_client.execute_contract(contract)
            verified_bundle = verifier_client.audit_and_verify(submitted, submit_review=True)
            final_contract = verified_bundle["contract"]

            after_trust = {
                aid: round(session.get(Agent, aid).trust_score, 4)
                for aid in before_trust
                if session.get(Agent, aid) is not None
            }
            return {
                "status": final_contract["status"],
                "contract_id": final_contract["id"],
                "worker_id": final_contract["worker_id"],
                "verifier_id": final_contract["verifier_id"],
                "metrics": final_contract["output_payload"],
                "verification_report": final_contract["verification_report"],
                "trust_before": before_trust,
                "trust_after": after_trust,
                "attempts_count": 1,
            }

        # Standard autonomous discovery path (includes all active managed agents!).
        before_trust = {
            a.id: round(a.trust_score, 4)
            for a in session.exec(select(Agent)).all()
            if a.id in all_keys
        }
        workers_by_id: dict[str, Any] = {}
        verifiers_by_id: dict[str, Any] = {}
        for agent in session.exec(select(Agent)).all():
            if agent.id not in all_keys or agent.status.value != "ACTIVE":
                continue
            if "data_analysis" in agent.capabilities and {"read:dataset", "submit:report"}.issubset(set(agent.permissions)):
                behavior = app_state.custom_behaviors.get(agent.id, "honest")
                workers_by_id[agent.id] = (
                    _FabricatingAnalystClient(agent.id, all_keys[agent.id], client)
                    if behavior == "cheater"
                    else AnalystAgent(agent.id, all_keys[agent.id], client)
                )
            if "data_verification" in agent.capabilities and {"read:dataset", "verify:report"}.issubset(set(agent.permissions)):
                verifiers_by_id[agent.id] = VerifierAgent(agent.id, all_keys[agent.id], client)

        if not workers_by_id:
            raise RuntimeError("No ACTIVE worker agent available; resume one or reset.")
        if not verifiers_by_id:
            raise RuntimeError("No ACTIVE verifier agent available; resume one or reset.")

        unmanaged = [
            a.id for a in session.exec(select(Agent)).all() if a.id not in all_keys
        ]

    result = run_three_agent_audit(
        scout=scout,
        workers_by_id=workers_by_id,
        verifiers_by_id=verifiers_by_id,
        amount_column=amount_column,
        anomaly_threshold=anomaly_threshold,
        filters=filters,
        goal=goal,
        initial_excluded=unmanaged,
    )

    with Session(app_state.engine) as session:
        after_trust = {
            a.id: round(a.trust_score, 4)
            for a in session.exec(select(Agent)).all()
            if a.id in before_trust
        }

    return {
        "status": result["status"],
        "contract_id": result["final_contract"]["id"],
        "worker_id": result["final_contract"]["worker_id"],
        "verifier_id": result["final_contract"]["verifier_id"],
        "metrics": result["final_contract"]["output_payload"],
        "verification_report": result["final_contract"]["verification_report"],
        "trust_before": before_trust,
        "trust_after": after_trust,
        "attempts_count": len(result["attempts"]),
    }


def _purge_agents_data(session: Session, agent_ids: list[str]) -> None:
    """Remove prior records belonging solely to the given demo attack agents."""
    if not agent_ids:
        return
    id_set = set(agent_ids)
    contract_ids = list(
        session.exec(
            select(TaskContract.id).where(
                or_(
                    TaskContract.requester_id.in_(id_set),
                    TaskContract.worker_id.in_(id_set),
                    TaskContract.verifier_id.in_(id_set),
                )
            )
        ).all()
    )
    # Include any child contracts spawned by those contracts (e.g. bad_work reroute).
    if contract_ids:
        child_ids = list(
            session.exec(
                select(TaskContract.id).where(
                    TaskContract.parent_contract_id.in_(contract_ids)
                )
            ).all()
        )
        all_cids = list(set(contract_ids + child_ids))
        session.exec(delete(ActionLedger).where(ActionLedger.contract_id.in_(all_cids)))
        session.exec(delete(Review).where(Review.contract_id.in_(all_cids)))
        session.exec(delete(ChannelMessage).where(ChannelMessage.thread_id.in_(all_cids)))
        session.exec(delete(TaskContract).where(TaskContract.id.in_(all_cids)))

    session.exec(
        delete(Review).where(
            or_(Review.reviewer_id.in_(id_set), Review.target_agent_id.in_(id_set))
        )
    )
    session.exec(delete(UsedNonce).where(UsedNonce.agent_id.in_(id_set)))
    # AuditEvent is intentionally NOT deleted here so the SHA-256 hash chain stays
    # strictly append-only and verifiable across live attack re-runs.
    session.exec(delete(ChannelMessage).where(ChannelMessage.sender_id.in_(id_set)))
    session.exec(delete(Agent).where(Agent.id.in_(id_set)))
    session.commit()


def run_live_discovery(
    app_state: Any,
    required_capability: str,
    required_permissions: list[str],
    min_trust: float = 0.40,
    exclude_agents: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Run an explainable autonomous discovery funnel from agent_scout_01."""
    with Session(app_state.engine) as session:
        return discovery.explain_discovery_funnel(
            session,
            DiscoverRequest(
                requester_id="agent_scout_01",
                required_capability=required_capability,
                required_permissions=required_permissions,
                min_trust=min_trust,
                exclude_agents=exclude_agents or [],
            ),
        )


def run_live_attack(attack_name: str, app_state: Any, *, rerun: bool = False) -> dict[str, Any]:
    """Run one named attack directly against the live app DB."""
    from backend.attacks.attack_bad_work import run_bad_work_attack
    from backend.attacks.attack_fake_reviews import run_fake_reviews_attack
    from backend.attacks.attack_impersonation import run_impersonation_attack

    client = SignedCoreClient(app_state.engine, app_state.verifier)
    normalized = attack_name.strip().lower()

    attack_agent_map = {
        "impersonation": ["rogue_imposter"],
        "fake_reviews": ["bad_agent_sybil", "sybil_1", "sybil_2", "sybil_3", "sybil_4", "sybil_5"],
        "bad_work": ["bad_agent_lazy"],
    }
    if normalized not in attack_agent_map:
        raise KeyError(
            f"Unknown attack '{attack_name}'. Valid options: impersonation, fake_reviews, bad_work."
        )

    if rerun:
        with Session(app_state.engine) as session:
            _purge_agents_data(session, attack_agent_map[normalized])
            for aid in attack_agent_map[normalized]:
                app_state.worker_runners.pop(aid, None)

    if normalized == "impersonation":
        return run_impersonation_attack(
            client=client, engine=app_state.engine, seed_keys=app_state.seed_keys
        )
    if normalized == "fake_reviews":
        return run_fake_reviews_attack(
            client=client, engine=app_state.engine, seed_keys=app_state.seed_keys
        )
    return run_bad_work_attack(
        client=client,
        engine=app_state.engine,
        seed_keys=app_state.seed_keys,
        worker_runners=app_state.worker_runners,
    )


def run_canary_cheater_demo(app_state: Any) -> dict[str, Any]:
    """Register a fresh dishonest worker and catch it using the real Canary honeypot."""
    from backend.attacks.attack_bad_work import fabricate_bad_metrics
    from backend.models import CanaryInjectRequest

    cheater_id = "canary_cheater_01"
    with Session(app_state.engine) as session:
        _purge_agents_data(session, [cheater_id])
        registry.register_agent(
            session=session,
            agent_id=cheater_id,
            name="Suspicious Worker (Canary Test)",
            owner_id="untrusted_vendor",
            capabilities=["data_analysis", "csv_audit"],
            permissions=["read:dataset", "submit:report"],
            initial_trust=0.65,
            is_seed_trusted=False,
        )
        app_state.worker_runners[cheater_id] = lambda task: fabricate_bad_metrics(
            task.get("input_payload", {})
        )
        result = canary.inject_canary_task(
            session=session,
            request=CanaryInjectRequest(
                target_agent_id=cheater_id,
                reason="Live canary trap test against a dishonest worker.",
            ),
            worker_runners=app_state.worker_runners,
        )
        return result.model_dump(mode="json")


def reset_demo_network(app_state: Any) -> dict[str, Any]:
    """Wipe all tables and cleanly re-seed the 3 honest agents with fresh Ed25519 keys."""
    canary.cleanup_canary_files()
    with Session(app_state.engine) as session:
        session.exec(delete(ActionLedger))
        session.exec(delete(Review))
        session.exec(delete(AuditEvent))
        session.exec(delete(ChannelMessage))
        session.exec(delete(UsedNonce))
        session.exec(delete(TaskContract))
        session.exec(delete(Agent))
        session.commit()

        app_state.seed_keys = registry.seed_default_agents(session)
        app_state.custom_keys.clear()
        app_state.custom_behaviors.clear()
        app_state.worker_runners.clear()
        app_state.worker_runners["agent_analyst_01"] = make_honest_worker_runner()
        agents = [a.model_dump(mode="json") for a in registry.list_agents(session)]

    return {
        "status": "reset",
        "auth_scheme": app_state.verifier.scheme,
        "agents": agents,
    }
