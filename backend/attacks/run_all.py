"""One-command runner for all three required attack simulations.

Usage:
    python -m backend.attacks.run_all
    python -m backend.attacks.run_all --json
"""

from __future__ import annotations

import argparse
import json
import sys

from backend.attacks.attack_bad_work import run_bad_work_attack
from backend.attacks.attack_fake_reviews import run_fake_reviews_attack
from backend.attacks.attack_impersonation import run_impersonation_attack


def run_all_attacks() -> dict:
    """Run all three attack simulations in isolated SQLite databases."""
    results = [
        run_impersonation_attack(),
        run_fake_reviews_attack(),
        run_bad_work_attack(),
    ]
    return {
        "all_survived": all(r["survived"] for r in results),
        "attacks": results,
    }


def _print_report(summary: dict) -> None:
    print("=" * 72)
    print("AI AGENT SOCIAL NETWORK - THREE-ATTACK SECURITY SUITE")
    print("=" * 72)
    for item in summary["attacks"]:
        verdict = "SURVIVED" if item["survived"] else "FAILED"
        print(f"\n[{verdict}] Attack: {item['attack'].upper()}")
        print(f"  What tried : {item['what_bad_agent_tried']}")
        print(f"  Response   : {item['how_network_responded']}")
        print(f"  Reputation : {json.dumps(item['reputation_outcome'])}")
    print("\n" + "=" * 72)
    print(f"OVERALL: {'ALL 3 ATTACKS SURVIVED' if summary['all_survived'] else 'ONE OR MORE FAILED'}")
    print("=" * 72)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run all three agent-network attacks.")
    parser.add_argument("--json", action="store_true", help="Print structured JSON output.")
    args = parser.parse_args(argv)

    summary = run_all_attacks()
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        _print_report(summary)
    return 0 if summary["all_survived"] else 1


if __name__ == "__main__":
    sys.exit(main())
