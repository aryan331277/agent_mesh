"""Verifier agent: independently recomputes CSV metrics and audits worker output."""

from __future__ import annotations

import csv
import hashlib
import math
import statistics
from typing import Any

from backend.agents.analyst_agent import (
    DEFAULT_AMOUNT_COLUMN,
    DEFAULT_ANOMALY_THRESHOLD,
    DEFAULT_DATASET,
    resolve_dataset_path,
)
from backend.agents.base import BaseAgent
from backend.agents.llm import generate_verifier_verdict

VERIFIED_FIELDS = (
    "row_count",
    "total_volume",
    "mean_value",
    "min_value",
    "max_value",
    "anomaly_count",
    "sha256",
)


def independently_compute_metrics(
    dataset_name: str,
    amount_column: str,
    anomaly_threshold: float,
    filters: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Independently read raw CSV bytes, hash them, filter rows, and recompute stats."""
    path = resolve_dataset_path(dataset_name)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    active_filters = {k: str(v) for k, v in (filters or {}).items() if v}

    values: list[float] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or amount_column not in reader.fieldnames:
            raise ValueError(f"Column '{amount_column}' missing from '{dataset_name}'.")
        for row in reader:
            if active_filters and any(
                str(row.get(col, "")).strip().lower() != str(val).strip().lower()
                for col, val in active_filters.items()
            ):
                continue
            values.append(float(row[amount_column]))

    if not values:
        raise ValueError(f"Dataset '{dataset_name}' matched zero rows with filters {active_filters}.")

    result: dict[str, Any] = {
        "dataset": path.name,
        "amount_column": amount_column,
        "anomaly_threshold": float(anomaly_threshold),
        "row_count": len(values),
        "total_volume": round(sum(values), 2),
        "mean_value": round(statistics.mean(values), 2),
        "min_value": round(min(values), 2),
        "max_value": round(max(values), 2),
        "anomaly_count": sum(1 for v in values if v > anomaly_threshold),
        "sha256": digest,
    }
    if active_filters:
        result["filters"] = active_filters
    return result


def _values_match(expected: Any, submitted: Any) -> bool:
    if isinstance(expected, float) and isinstance(submitted, (int, float)):
        return math.isclose(expected, float(submitted), rel_tol=0.0, abs_tol=0.01)
    return expected == submitted


class VerifierAgent(BaseAgent):
    """Autonomous compliance auditor that independently verifies CSV audit submissions."""

    def audit_and_verify(
        self, contract: dict[str, Any], *, submit_review: bool = True
    ) -> dict[str, Any]:
        """Recompute CSV metrics, compare against submission, submit verdict, and review."""
        contract_id = contract["id"]
        input_payload = contract.get("input_payload", {})
        submitted = contract.get("output_payload") or {}

        expected = independently_compute_metrics(
            dataset_name=input_payload.get("dataset", DEFAULT_DATASET),
            amount_column=input_payload.get("amount_column", DEFAULT_AMOUNT_COLUMN),
            anomaly_threshold=float(
                input_payload.get("anomaly_threshold", DEFAULT_ANOMALY_THRESHOLD)
            ),
            filters=input_payload.get("filters"),
        )

        mismatches: dict[str, dict[str, Any]] = {}
        for field in VERIFIED_FIELDS:
            if field not in submitted or not _values_match(expected[field], submitted[field]):
                mismatches[field] = {
                    "expected": expected[field],
                    "submitted": submitted.get(field),
                }

        passed = len(mismatches) == 0
        # Deterministic pass/fail and mismatches are decided first; LLM only writes the narrative.
        verdict = generate_verifier_verdict(
            passed=passed,
            dataset=expected["dataset"],
            mismatches=mismatches,
            expected_metrics=expected,
        )

        verify_resp = self.post_signed(
            f"/contracts/{contract_id}/verify",
            {
                "passed": passed,
                "reason": verdict.text,
                "expected_metrics": expected,
                "mismatches": mismatches,
                "reasoning_mode": verdict.reasoning_mode,
                "llm_model": verdict.model,
                "llm_latency_ms": verdict.latency_ms,
            },
        )
        verify_resp.raise_for_status()
        updated_contract = verify_resp.json()

        review_result = None
        if submit_review and updated_contract.get("worker_id") and passed:
            review_resp = self.post_signed(
                "/reviews",
                {
                    "contract_id": contract_id,
                    "reviewer_id": self.agent_id,
                    "target_agent_id": updated_contract["worker_id"],
                    "rating": 1.0,
                    "reason": f"Verified accurate audit output for '{expected['dataset']}'.",
                },
            )
            review_resp.raise_for_status()
            review_result = review_resp.json()

        return {"contract": updated_contract, "review": review_result}
