"""Analyst agent: executes deterministic real CSV parsing, filtering, metrics, and SHA-256."""

from __future__ import annotations

import csv
import hashlib
import statistics
from pathlib import Path
from typing import Any, Optional

from backend.agents.base import BaseAgent
from backend.agents.llm import generate_analyst_summary

SAMPLE_DATA_DIR = Path(__file__).resolve().parents[2] / "sample_data"
DEFAULT_DATASET = "supermarket_Sales.csv"
DEFAULT_AMOUNT_COLUMN = "Total"
DEFAULT_ANOMALY_THRESHOLD = 900.0

NUMERIC_COLUMNS = (
    "Total",
    "Unit price",
    "Quantity",
    "Tax 5%",
    "Cost of goods sold",
    "Gross income",
    "Customer stratification rating",
)
FILTERABLE_COLUMNS = (
    "Branch",
    "City",
    "Customer type",
    "Gender",
    "Product line",
    "Payment",
)


def resolve_dataset_path(dataset_name: str) -> Path:
    """Resolve a dataset filename strictly inside sample_data/ to block path traversal."""
    base_dir = SAMPLE_DATA_DIR.resolve()
    candidate = (base_dir / dataset_name).resolve()
    try:
        candidate.relative_to(base_dir)
    except ValueError as exc:
        raise ValueError(f"Dataset path '{dataset_name}' escapes sample_data/.") from exc
    if not candidate.is_file():
        raise FileNotFoundError(f"Dataset file '{candidate}' does not exist.")
    return candidate


def _row_matches_filters(row: dict[str, str], filters: dict[str, str]) -> bool:
    for col, expected in filters.items():
        actual = str(row.get(col, "")).strip().lower()
        if actual != str(expected).strip().lower():
            return False
    return True


def analyze_csv(
    dataset_name: str = DEFAULT_DATASET,
    amount_column: str = DEFAULT_AMOUNT_COLUMN,
    anomaly_threshold: float = DEFAULT_ANOMALY_THRESHOLD,
    filters: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Compute exact real metrics and SHA-256 checksum for a CSV dataset (with optional filters)."""
    path = resolve_dataset_path(dataset_name)
    raw_bytes = path.read_bytes()
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    active_filters = {k: str(v) for k, v in (filters or {}).items() if v}

    amounts: list[float] = []
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or amount_column not in reader.fieldnames:
            raise ValueError(
                f"Column '{amount_column}' not found in '{dataset_name}'. "
                f"Available columns: {reader.fieldnames}"
            )
        for col in active_filters:
            if col not in reader.fieldnames:
                raise ValueError(
                    f"Filter column '{col}' not found in '{dataset_name}'."
                )
        for row in reader:
            if active_filters and not _row_matches_filters(row, active_filters):
                continue
            amounts.append(float(row[amount_column]))

    if not amounts:
        raise ValueError(
            f"Dataset '{dataset_name}' matched zero rows with filters {active_filters}."
        )

    anomaly_count = sum(1 for value in amounts if value > anomaly_threshold)
    result: dict[str, Any] = {
        "dataset": path.name,
        "amount_column": amount_column,
        "anomaly_threshold": float(anomaly_threshold),
        "row_count": len(amounts),
        "total_volume": round(sum(amounts), 2),
        "mean_value": round(statistics.mean(amounts), 2),
        "min_value": round(min(amounts), 2),
        "max_value": round(max(amounts), 2),
        "anomaly_count": anomaly_count,
        "sha256": sha256_hex,
    }
    if active_filters:
        result["filters"] = active_filters
    return result


class AnalystAgent(BaseAgent):
    """Autonomous worker agent that accepts CSV audit contracts and submits real metrics."""

    def execute_contract(self, contract: dict[str, Any]) -> dict[str, Any]:
        """Accept the contract, compute real metrics from the CSV, and submit the report."""
        contract_id = contract["id"]
        accept_resp = self.post_signed(
            f"/contracts/{contract_id}/accept", {"worker_id": self.agent_id}
        )
        accept_resp.raise_for_status()

        payload = contract.get("input_payload", {})
        metrics = analyze_csv(
            dataset_name=payload.get("dataset", DEFAULT_DATASET),
            amount_column=payload.get("amount_column", DEFAULT_AMOUNT_COLUMN),
            anomaly_threshold=float(payload.get("anomaly_threshold", DEFAULT_ANOMALY_THRESHOLD)),
            filters=payload.get("filters"),
        )
        # LLM interprets exact computed metrics; never alters numbers or checksums.
        summary = generate_analyst_summary(metrics)
        output_payload = {
            **metrics,
            "executive_summary": summary.text,
            "reasoning_mode": summary.reasoning_mode,
            "llm_model": summary.model,
            "llm_latency_ms": summary.latency_ms,
        }

        submit_resp = self.post_signed(
            f"/contracts/{contract_id}/submit", {"output_payload": output_payload}
        )
        submit_resp.raise_for_status()
        return submit_resp.json()
