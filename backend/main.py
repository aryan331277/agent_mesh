"""FastAPI application for the AI Agent Social Network (Backend Phase 2)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Iterator, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlmodel import Session, select

from backend.agents.llm import get_groq_model, is_groq_configured
from backend.auth.guard import AuthGuardError, authenticate_agent_request
from backend.auth.verifier import Ed25519Verifier, IdentityVerifier, generate_ed25519_keypair
from backend.core import agent_cards, audit, canary, demo, discovery, ledger, orchestrator, registry, trust
from backend.core.orchestrator import ContractError
from backend.core.trust import TrustRuleError
from backend.db import create_db_engine, init_db
from backend.models import (
    ActionLedger,
    AdminActionRequest,
    AdminActionResponse,
    Agent,
    AgentDetailResponse,
    AgentPublic,
    AgentRegisterRequest,
    AgentRegisterResponse,
    AgentSpecParseRequest,
    AuditEvent,
    AuditVerifyResponse,
    CanaryInjectRequest,
    CanaryInjectResponse,
    ChannelMessage,
    ChannelPostRequest,
    ContractAcceptRequest,
    ContractCreateRequest,
    ContractStatus,
    ContractSubmitRequest,
    ContractVerifyRequest,
    CustomAgentCreateRequest,
    DemoTeamworkRequest,
    DiscoverRequest,
    DiscoverResponse,
    Review,
    ReviewCreateRequest,
    ReviewResponse,
    TaskContract,
    TrustAdjustRequest,
    UndoContractResponse,
)


class DemoDiscoverRequest(BaseModel):
    required_capability: str = "data_analysis"
    required_permissions: list[str] = ["read:dataset", "submit:report"]
    min_trust: float = 0.40
    exclude_agents: list[str] = []
from backend.social import discord_bridge, event_bus

load_dotenv()


def create_app(
    *,
    db_url: Optional[str] = None,
    verifier: Optional[IdentityVerifier] = None,
    seed: bool = True,
) -> FastAPI:
    """Create a FastAPI app with pluggable DB and IdentityVerifier (default: Ed25519)."""
    engine = create_db_engine(db_url)
    identity_verifier: IdentityVerifier = verifier or Ed25519Verifier()

    def get_session() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    async def verify_agent_request(
        request: Request,
        session: Session = Depends(get_session),
    ) -> Agent:
        raw_body = await request.body()
        try:
            return authenticate_agent_request(
                session=session,
                verifier=identity_verifier,
                headers=request.headers,
                raw_body=raw_body,
                path=request.url.path,
            )
        except AuthGuardError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"code": exc.code, "message": exc.message},
            )

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        init_db(engine)
        fastapi_app.state.engine = engine
        fastapi_app.state.verifier = identity_verifier
        fastapi_app.state.seed_keys = {}
        fastapi_app.state.custom_keys = {}
        fastapi_app.state.custom_behaviors = {}
        fastapi_app.state.worker_runners = {}
        reg_priv, reg_pub = generate_ed25519_keypair()
        fastapi_app.state.registry_private_key = reg_priv
        fastapi_app.state.registry_public_key = reg_pub
        if seed:
            with Session(engine) as session:
                fastapi_app.state.seed_keys = registry.seed_default_agents(session)
            fastapi_app.state.worker_runners["agent_analyst_01"] = demo.make_honest_worker_runner()
        try:
            yield
        finally:
            canary.cleanup_canary_files()
            engine.dispose()

    fastapi_app = FastAPI(
        title="AI Agent Social Network",
        description=(
            "Backend Phase 2: Ed25519 identity proofs, autonomous discovery, 3-agent CSV audit, "
            "trust/Sybil engine, canary tasks, cascading saga undo, and live demo endpoints."
        ),
        version="0.2.0",
        lifespan=lifespan,
    )
    fastapi_app.state.engine = engine
    fastapi_app.state.verifier = identity_verifier
    fastapi_app.state.seed_keys = {}
    fastapi_app.state.custom_keys = {}
    fastapi_app.state.custom_behaviors = {}
    fastapi_app.state.worker_runners = {}
    reg_priv, reg_pub = generate_ed25519_keypair()
    fastapi_app.state.registry_private_key = reg_priv
    fastapi_app.state.registry_public_key = reg_pub

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @fastapi_app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "auth_scheme": getattr(identity_verifier, "scheme", "ed25519"),
            "llm_configured": is_groq_configured(),
            "llm_model": get_groq_model(),
            "discord_configured": discord_bridge.is_discord_configured(),
            "probation_initial_trust": registry.PROBATION_INITIAL_TRUST,
            "discovery_trust_floor": trust.DISCOVERY_TRUST_FLOOR,
            "registry_public_key": fastapi_app.state.registry_public_key,
        }

    # ------------------------------------------------------------------
    # A2A-Compatible Signed Agent Cards (Registry Ed25519 Attestation)
    # ------------------------------------------------------------------

    @fastapi_app.get("/.well-known/agent-card.json")
    def well_known_agent_card(
        request: Request,
        session: Session = Depends(get_session),
    ) -> dict:
        agents = list(session.exec(select(Agent)).all())
        counts = {a.id: registry.count_completed_tasks(session, a.id) for a in agents}
        return agent_cards.build_directory_card(
            agents,
            completed_counts=counts,
            registry_private_key=fastapi_app.state.registry_private_key,
            registry_public_key=fastapi_app.state.registry_public_key,
            base_url=str(request.base_url).rstrip("/"),
        )

    @fastapi_app.get("/agents/{agent_id}/card")
    def get_agent_card_endpoint(
        agent_id: str,
        request: Request,
        session: Session = Depends(get_session),
    ) -> dict:
        agent = session.get(Agent, agent_id)
        if agent is None:
            raise HTTPException(
                status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": f"Agent '{agent_id}' not found."}
            )
        return agent_cards.build_agent_card(
            agent,
            completed_tasks=registry.count_completed_tasks(session, agent.id),
            registry_private_key=fastapi_app.state.registry_private_key,
            registry_public_key=fastapi_app.state.registry_public_key,
            base_url=str(request.base_url).rstrip("/"),
        )

    @fastapi_app.get("/agents/{agent_id}/card/verify")
    def verify_agent_card_endpoint(
        agent_id: str,
        request: Request,
        session: Session = Depends(get_session),
    ) -> dict:
        agent = session.get(Agent, agent_id)
        if agent is None:
            raise HTTPException(
                status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": f"Agent '{agent_id}' not found."}
            )
        card = agent_cards.build_agent_card(
            agent,
            completed_tasks=registry.count_completed_tasks(session, agent.id),
            registry_private_key=fastapi_app.state.registry_private_key,
            registry_public_key=fastapi_app.state.registry_public_key,
            base_url=str(request.base_url).rstrip("/"),
        )
        return agent_cards.verify_agent_card(card, fastapi_app.state.registry_public_key)

    @fastapi_app.post("/agents/cards/verify")
    def verify_submitted_agent_card(card: dict) -> dict:
        return agent_cards.verify_agent_card(card, fastapi_app.state.registry_public_key)

    # ------------------------------------------------------------------
    # Pillar 1: Agent Profiles & Ed25519 Public-Key Registration
    # ------------------------------------------------------------------

    @fastapi_app.post("/agents/register", response_model=AgentRegisterResponse, status_code=201)
    def register_agent_endpoint(
        payload: AgentRegisterRequest,
        session: Session = Depends(get_session),
    ) -> AgentRegisterResponse:
        try:
            agent, private_key = registry.register_agent(
                session=session,
                agent_id=payload.id,
                name=payload.name,
                owner_id=payload.owner_id,
                capabilities=payload.capabilities,
                permissions=payload.permissions,
                initial_trust=registry.PROBATION_INITIAL_TRUST,
                is_seed_trusted=False,
                public_key=payload.public_key,
            )
        except ValueError as exc:
            msg = str(exc)
            code = "AGENT_EXISTS" if "already registered" in msg else "INVALID_PUBLIC_KEY"
            status_code = 409 if code == "AGENT_EXISTS" else 400
            raise HTTPException(status_code=status_code, detail={"code": code, "message": msg})
        return AgentRegisterResponse(
            agent=registry.to_public(session, agent),
            public_key=agent.public_credential,
            private_key=private_key,
            auth_scheme=getattr(identity_verifier, "scheme", "ed25519"),
        )

    @fastapi_app.get("/agents", response_model=list[AgentPublic])
    def list_agents_endpoint(session: Session = Depends(get_session)) -> list[AgentPublic]:
        return registry.list_agents(session)

    @fastapi_app.get("/agents/{agent_id}", response_model=AgentDetailResponse)
    def get_agent_endpoint(
        agent_id: str, session: Session = Depends(get_session)
    ) -> AgentDetailResponse:
        try:
            return registry.get_agent_detail(session, agent_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": str(exc)})

    # ------------------------------------------------------------------
    # Pillar 2: Autonomous Discovery
    # ------------------------------------------------------------------

    @fastapi_app.post("/discover", response_model=DiscoverResponse)
    def discover_endpoint(
        payload: DiscoverRequest,
        _agent: Agent = Depends(verify_agent_request),
        session: Session = Depends(get_session),
    ) -> DiscoverResponse:
        return discovery.discover_partner(session, payload)

    # ------------------------------------------------------------------
    # Pillar 3: Task Contracts & 3-Agent Teamwork
    # ------------------------------------------------------------------

    @fastapi_app.get("/contracts", response_model=list[TaskContract])
    def list_contracts_endpoint(
        status: Optional[ContractStatus] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        session: Session = Depends(get_session),
    ) -> list[TaskContract]:
        return orchestrator.list_contracts(session, status=status, limit=limit)

    @fastapi_app.get("/contracts/{contract_id}", response_model=TaskContract)
    def get_contract_endpoint(
        contract_id: str, session: Session = Depends(get_session)
    ) -> TaskContract:
        contract = session.get(TaskContract, contract_id)
        if contract is None:
            raise HTTPException(status_code=404, detail={"code": "CONTRACT_NOT_FOUND"})
        return contract

    @fastapi_app.post("/contracts", response_model=TaskContract, status_code=201)
    def create_contract_endpoint(
        payload: ContractCreateRequest,
        agent: Agent = Depends(verify_agent_request),
        session: Session = Depends(get_session),
    ) -> TaskContract:
        try:
            return orchestrator.create_contract(session, agent, payload)
        except ContractError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            )

    @fastapi_app.post("/contracts/{contract_id}/accept", response_model=TaskContract)
    def accept_contract_endpoint(
        contract_id: str,
        _payload: ContractAcceptRequest,
        agent: Agent = Depends(verify_agent_request),
        session: Session = Depends(get_session),
    ) -> TaskContract:
        try:
            return orchestrator.accept_contract(session, contract_id, agent)
        except ContractError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            )

    @fastapi_app.post("/contracts/{contract_id}/submit", response_model=TaskContract)
    def submit_contract_endpoint(
        contract_id: str,
        payload: ContractSubmitRequest,
        agent: Agent = Depends(verify_agent_request),
        session: Session = Depends(get_session),
    ) -> TaskContract:
        try:
            return orchestrator.submit_contract(session, contract_id, agent, payload.output_payload)
        except ContractError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            )

    @fastapi_app.post("/contracts/{contract_id}/verify", response_model=TaskContract)
    def verify_contract_endpoint(
        contract_id: str,
        payload: ContractVerifyRequest,
        agent: Agent = Depends(verify_agent_request),
        session: Session = Depends(get_session),
    ) -> TaskContract:
        try:
            return orchestrator.verify_contract(session, contract_id, agent, payload)
        except ContractError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            )

    # ------------------------------------------------------------------
    # Pillar 4: Trust & Reputation Reviews
    # ------------------------------------------------------------------

    @fastapi_app.get("/reviews", response_model=list[Review])
    def list_reviews_endpoint(
        limit: int = Query(default=200, ge=1, le=1000),
        session: Session = Depends(get_session),
    ) -> list[Review]:
        return list(
            session.exec(select(Review).order_by(Review.created_at.desc()).limit(limit)).all()
        )

    @fastapi_app.post("/reviews", response_model=ReviewResponse)
    def create_review_endpoint(
        payload: ReviewCreateRequest,
        agent: Agent = Depends(verify_agent_request),
        session: Session = Depends(get_session),
    ) -> ReviewResponse:
        try:
            return trust.submit_review(session, agent, payload)
        except TrustRuleError as exc:
            raise HTTPException(
                status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
            )

    # ------------------------------------------------------------------
    # Pillar 5: Human Control Plane (Audit, Kill Switches, Canary, Undo)
    # ------------------------------------------------------------------

    @fastapi_app.get("/audit", response_model=list[AuditEvent])
    def get_audit_endpoint(
        agent_id: Optional[str] = Query(default=None),
        contract_id: Optional[str] = Query(default=None),
        action: Optional[str] = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        session: Session = Depends(get_session),
    ) -> list[AuditEvent]:
        return audit.list_audit_events(
            session, agent_id=agent_id, contract_id=contract_id, action=action, limit=limit
        )

    @fastapi_app.get("/audit/verify", response_model=AuditVerifyResponse)
    def verify_audit_endpoint(session: Session = Depends(get_session)) -> AuditVerifyResponse:
        return audit.verify_audit_chain(session)

    @fastapi_app.post("/demo/audit/tamper-check")
    def demo_audit_tamper_check(session: Session = Depends(get_session)) -> dict:
        return audit.simulate_audit_tamper_check(session)

    @fastapi_app.get("/ledger", response_model=list[ActionLedger])
    def get_ledger_endpoint(
        contract_id: Optional[str] = Query(default=None),
        limit: int = Query(default=300, ge=1, le=1000),
        session: Session = Depends(get_session),
    ) -> list[ActionLedger]:
        return ledger.list_ledger_entries(session, contract_id=contract_id, limit=limit)

    @fastapi_app.post("/admin/agents/{agent_id}/halt", response_model=AdminActionResponse)
    def halt_agent_endpoint(
        agent_id: str,
        payload: AdminActionRequest = AdminActionRequest(),
        session: Session = Depends(get_session),
    ) -> AdminActionResponse:
        try:
            return audit.halt_agent(session, agent_id, payload.reason)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": str(exc)})

    @fastapi_app.post("/admin/halt-all", response_model=AdminActionResponse)
    def halt_all_endpoint(
        payload: AdminActionRequest = AdminActionRequest(),
        session: Session = Depends(get_session),
    ) -> AdminActionResponse:
        return audit.halt_all_agents(session, payload.reason)

    @fastapi_app.post("/admin/agents/{agent_id}/resume", response_model=AdminActionResponse)
    def resume_agent_endpoint(
        agent_id: str,
        payload: AdminActionRequest = AdminActionRequest(),
        session: Session = Depends(get_session),
    ) -> AdminActionResponse:
        try:
            return audit.resume_agent(session, agent_id, payload.reason)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": str(exc)})

    @fastapi_app.post("/admin/agents/{agent_id}/trust")
    def set_agent_trust_endpoint(
        agent_id: str,
        payload: TrustAdjustRequest,
        session: Session = Depends(get_session),
    ) -> dict:
        try:
            return audit.set_agent_trust(session, agent_id, payload.trust_score, payload.reason)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": str(exc)})

    @fastapi_app.post("/admin/canary/inject", response_model=CanaryInjectResponse)
    def inject_canary_endpoint(
        payload: CanaryInjectRequest = CanaryInjectRequest(),
        session: Session = Depends(get_session),
    ) -> CanaryInjectResponse:
        try:
            return canary.inject_canary_task(
                session=session,
                request=payload,
                worker_runners=fastapi_app.state.worker_runners,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail={"code": "AGENT_NOT_FOUND", "message": str(exc)})
        except ValueError as exc:
            raise HTTPException(status_code=409, detail={"code": "CANARY_UNAVAILABLE", "message": str(exc)})

    @fastapi_app.post("/admin/contracts/{contract_id}/undo", response_model=UndoContractResponse)
    def undo_contract_endpoint(
        contract_id: str,
        payload: AdminActionRequest = AdminActionRequest(reason="Human operator triggered Saga Undo."),
        session: Session = Depends(get_session),
    ) -> UndoContractResponse:
        try:
            return ledger.undo_contract_saga(session, contract_id, payload.reason)
        except LookupError as exc:
            raise HTTPException(
                status_code=404, detail={"code": "CONTRACT_NOT_FOUND", "message": str(exc)}
            )

    # ------------------------------------------------------------------
    # UI-Ready Demo Endpoints
    # ------------------------------------------------------------------

    @fastapi_app.post("/demo/parse-agent-spec")
    def demo_parse_agent_spec(
        payload: AgentSpecParseRequest,
        session: Session = Depends(get_session),
    ) -> dict:
        res = demo.parse_custom_agent_specs(payload.prompt)
        if res.get("flagged_injections"):
            audit.record_audit(
                session=session,
                actor_id="prompt_guard",
                action="PROMPT_INJECTION_FLAGGED",
                target_id="agent_spec_parser",
                reason=(
                    f"Prompt-injection patterns flagged during custom agent parsing: "
                    f"{', '.join(res['flagged_injections'])}."
                ),
                metadata={"hits": res["flagged_injections"]},
            )
            event_bus.publish(
                session=session,
                channel="#security-alerts",
                sender_id="prompt_guard",
                content=(
                    f"PROMPT_INJECTION_FLAGGED in custom agent prompt: "
                    f"{', '.join(res['flagged_injections'])}."
                ),
            )
        return res

    @fastapi_app.post("/demo/agents/create", status_code=201)
    def demo_create_custom_agent(payload: CustomAgentCreateRequest) -> dict:
        try:
            return demo.create_custom_demo_agent(fastapi_app.state, payload)
        except ValueError as exc:
            raise HTTPException(
                status_code=409, detail={"code": "AGENT_CREATE_FAILED", "message": str(exc)}
            )

    @fastapi_app.post("/demo/run-teamwork")
    def demo_run_teamwork(
        payload: DemoTeamworkRequest = DemoTeamworkRequest(),
    ) -> dict:
        try:
            return demo.run_live_teamwork(
                fastapi_app.state,
                amount_column=payload.amount_column,
                anomaly_threshold=payload.anomaly_threshold,
                goal=payload.goal,
                worker_id=payload.worker_id,
                verifier_id=payload.verifier_id,
            )
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=409, detail={"code": "DEMO_STATE_ERROR", "message": str(exc)})

    @fastapi_app.post("/demo/discover")
    def demo_discover(payload: DemoDiscoverRequest = DemoDiscoverRequest()) -> dict:
        return demo.run_live_discovery(
            fastapi_app.state,
            required_capability=payload.required_capability,
            required_permissions=payload.required_permissions,
            min_trust=payload.min_trust,
            exclude_agents=payload.exclude_agents,
        )

    @fastapi_app.post("/demo/attacks/{attack_name}")
    def demo_run_attack(
        attack_name: str,
        rerun: bool = Query(default=False),
    ) -> dict:
        try:
            return demo.run_live_attack(attack_name, fastapi_app.state, rerun=rerun)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail={"code": "UNKNOWN_ATTACK", "message": str(exc)})
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "ALREADY_EXECUTED",
                    "message": f"{exc} Call POST /demo/reset before re-running this attack.",
                },
            )

    @fastapi_app.post("/demo/canary-test-cheater")
    def demo_canary_test_cheater() -> dict:
        return demo.run_canary_cheater_demo(fastapi_app.state)

    @fastapi_app.post("/demo/discord/post-profiles")
    def demo_post_discord_profiles(session: Session = Depends(get_session)) -> dict:
        agents = [a.model_dump(mode="json") for a in registry.list_agents(session)]
        sent = discord_bridge.mirror_profile_cards(agents)
        return {"sent": sent, "total": len(agents)}

    @fastapi_app.post("/demo/reset")
    def demo_reset() -> dict:
        return demo.reset_demo_network(fastapi_app.state)

    # ------------------------------------------------------------------
    # Bonus: Slack-Style Social Channels
    # ------------------------------------------------------------------

    @fastapi_app.get("/channels", response_model=list[ChannelMessage])
    def list_channels_endpoint(
        channel: Optional[str] = Query(default=None),
        thread_id: Optional[str] = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        session: Session = Depends(get_session),
    ) -> list[ChannelMessage]:
        return event_bus.list_messages(session, channel=channel, thread_id=thread_id, limit=limit)

    @fastapi_app.post("/channels/message", response_model=ChannelMessage, status_code=201)
    def post_channel_message_endpoint(
        payload: ChannelPostRequest,
        session: Session = Depends(get_session),
    ) -> ChannelMessage:
        return event_bus.publish(
            session=session,
            channel=payload.channel,
            sender_id=audit.HUMAN_ADMIN,
            content=payload.content.strip(),
            thread_id=payload.thread_id,
        )

    return fastapi_app


app = create_app()
