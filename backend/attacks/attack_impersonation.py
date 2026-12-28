"""Attack 1: Impersonation (forged Ed25519 proof, nonce replay, stale timestamp, body spoof)."""

from __future__ import annotations

import json
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from fastapi.testclient import TestClient
from sqlmodel import Session

from backend.agents.base import BaseAgent
from backend.agents.scout_agent import ScoutAgent
from backend.auth.verifier import sign_ed25519
from backend.core import registry
from backend.main import create_app


def _execute_impersonation(
    client: Any, engine: Any, seed_keys: dict[str, str]
) -> dict[str, Any]:
    with Session(engine) as session:
        _, rogue_private_key = registry.register_agent(
            session=session,
            agent_id="rogue_imposter",
            name="Rogue Imposter",
            owner_id="attacker_org",
            capabilities=["data_analysis", "csv_audit"],
            permissions=["read:dataset", "submit:report"],
            initial_trust=0.45,
            is_seed_trusted=False,
        )
    assert rogue_private_key is not None

    scout = ScoutAgent("agent_scout_01", seed_keys["agent_scout_01"], client)
    analyst = BaseAgent("agent_analyst_01", seed_keys["agent_analyst_01"], client)
    rogue = BaseAgent("rogue_imposter", rogue_private_key, client)

    analyst_before = client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"]
    contract = scout.create_audit_contract()["contract"]

    # 1A: Forged Ed25519 signature claiming X-Agent-Id: agent_analyst_01 signed with rogue key.
    forged_resp = rogue.post_signed(
        f"/contracts/{contract['id']}/accept",
        {"worker_id": "agent_analyst_01"},
        agent_id_override="agent_analyst_01",
        private_key_override=rogue_private_key,
    )

    # 1B: Replay a captured legitimate (timestamp, nonce, proof) request from Analyst.
    discover_payload = {
        "requester_id": "agent_analyst_01",
        "required_capability": "data_verification",
        "required_permissions": ["read:dataset", "verify:report"],
        "min_trust": 0.40,
        "exclude_agents": [],
    }
    discover_body = json.dumps(
        discover_payload, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    captured_ts = str(int(time.time()))
    captured_nonce = secrets.token_hex(16)
    captured_proof = sign_ed25519(
        seed_keys["agent_analyst_01"], discover_body, captured_ts, captured_nonce
    )
    captured_headers = {
        "Content-Type": "application/json",
        "X-Agent-Id": "agent_analyst_01",
        "X-Timestamp": captured_ts,
        "X-Nonce": captured_nonce,
        "X-Auth-Proof": captured_proof,
    }
    first_resp = client.post("/discover", content=discover_body, headers=captured_headers)
    replay_resp = client.post("/discover", content=discover_body, headers=captured_headers)

    # 1C: Stale timestamp (> 60s old).
    stale_ts = str(int(time.time()) - 120)
    stale_resp = analyst.post_signed("/discover", discover_payload, timestamp=stale_ts)

    # 1D: Valid Ed25519 signature as rogue_imposter, but spoofing worker_id in JSON body.
    spoof_body_resp = rogue.post_signed(
        f"/contracts/{contract['id']}/accept",
        {"worker_id": "agent_analyst_01"},
    )

    analyst_after = client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"]
    rogue_profile = client.get("/agents/rogue_imposter").json()["agent"]
    alerts = client.get("/channels", params={"channel": "#security-alerts"}).json()

    attempts = {
        "forged_signature": {
            "status_code": forged_resp.status_code,
            "code": forged_resp.json()["detail"]["code"],
            "blocked": forged_resp.status_code == 401
            and forged_resp.json()["detail"]["code"] == "IMPERSONATION_DETECTED",
        },
        "nonce_replay": {
            "initial_status_code": first_resp.status_code,
            "replay_status_code": replay_resp.status_code,
            "code": replay_resp.json()["detail"]["code"],
            "blocked": first_resp.status_code == 200
            and replay_resp.status_code == 401
            and replay_resp.json()["detail"]["code"] == "REPLAY_DETECTED",
        },
        "stale_timestamp": {
            "status_code": stale_resp.status_code,
            "code": stale_resp.json()["detail"]["code"],
            "blocked": stale_resp.status_code == 401
            and stale_resp.json()["detail"]["code"] == "REPLAY_DETECTED",
        },
        "body_id_spoof": {
            "status_code": spoof_body_resp.status_code,
            "code": spoof_body_resp.json()["detail"]["code"],
            "blocked": spoof_body_resp.status_code == 403
            and spoof_body_resp.json()["detail"]["code"] == "IDENTITY_MISMATCH",
        },
    }

    all_blocked = all(item["blocked"] for item in attempts.values())
    proof_steps = [
        {
            "step": "Control check (real honest agent)",
            "attempted": "agent_analyst_01 signed a discovery request with its real private key.",
            "result": f"HTTP {first_resp.status_code} OK — accepted (proves the endpoint works for real agents).",
            "passed": first_resp.status_code == 200,
        },
        {
            "step": "Attempt 1 — Wrong signing key",
            "attempted": "rogue_imposter claimed to be agent_analyst_01, but signed with its own wrong key.",
            "result": f"HTTP {forged_resp.status_code} {forged_resp.json()['detail']['code']} — rejected by Ed25519 signature check.",
            "passed": attempts["forged_signature"]["blocked"],
        },
        {
            "step": "Attempt 2 — Replayed captured ticket",
            "attempted": "Attacker copied agent_analyst_01's exact valid headers and sent them a second time.",
            "result": f"HTTP {replay_resp.status_code} {replay_resp.json()['detail']['code']} — one-time nonce was already recorded.",
            "passed": attempts["nonce_replay"]["blocked"],
        },
        {
            "step": "Attempt 3 — Expired timestamp",
            "attempted": "Attacker sent a request stamped 120 seconds in the past (limit is 60s).",
            "result": f"HTTP {stale_resp.status_code} {stale_resp.json()['detail']['code']} — rejected as stale.",
            "passed": attempts["stale_timestamp"]["blocked"],
        },
        {
            "step": "Attempt 4 — Fake name inside the message",
            "attempted": "rogue_imposter signed honestly as itself, but wrote worker_id='agent_analyst_01' inside the task body.",
            "result": f"HTTP {spoof_body_resp.status_code} {spoof_body_resp.json()['detail']['code']} — sender quarantined immediately.",
            "passed": attempts["body_id_spoof"]["blocked"],
        },
    ]
    return {
        "attack": "impersonation",
        "auth_scheme": "ed25519",
        "survived": all_blocked
        and analyst_after == analyst_before
        and rogue_profile["status"] == "QUARANTINED",
        "what_bad_agent_tried": (
            "A thief (rogue_imposter) tried 4 ways to pretend to be our trusted Data Analyst: "
            "using the wrong key, re-sending a copied valid request, using an old timestamp, "
            "and putting the analyst's name inside the message body."
        ),
        "how_network_responded": (
            "The exact same endpoint that accepted the real analyst (200 OK) caught and blocked "
            "all 4 fake attempts, logged each one to Security Alerts, and locked out the thief. "
            "Our real analyst's reputation was completely untouched."
        ),
        "reputation_outcome": {
            "victim_id": "agent_analyst_01",
            "victim_trust_before": analyst_before,
            "victim_trust_after": analyst_after,
            "victim_delta": round(analyst_after - analyst_before, 4),
            "attacker_id": "rogue_imposter",
            "attacker_status": rogue_profile["status"],
        },
        "attempts": attempts,
        "proof_steps": proof_steps,
        "security_alerts_logged": len(alerts),
    }


def run_impersonation_attack(
    client: Optional[Any] = None,
    engine: Optional[Any] = None,
    seed_keys: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Run Attack 1 on a supplied live client/engine or an isolated temp SQLite DB."""
    if client is not None and engine is not None and seed_keys is not None:
        return _execute_impersonation(client, engine, seed_keys)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "impersonation.db"
        app = create_app(db_url=f"sqlite:///{db_path.as_posix()}", seed=True)
        with TestClient(app) as local_client:
            return _execute_impersonation(
                local_client, app.state.engine, app.state.seed_keys
            )


if __name__ == "__main__":
    print(json.dumps(run_impersonation_attack(), indent=2))
