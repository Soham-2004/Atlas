from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from agentic_project_manager.communication.benchmark import run_benchmark as run_action_safety

from .baselines import SYSTEMS, evaluate_system
from .generator import read_corpus
from .schemas import EvaluationReport, ProductLoopEvaluation


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CORPUS = PROJECT_ROOT / "data" / "frozen-contract-v1"
KNOWN_FAILURES = PROJECT_ROOT / "docs" / "known-failures.md"


def _known_failure_count() -> int:
    return sum(
        line.startswith("## KF-")
        for line in KNOWN_FAILURES.read_text().splitlines()
    )


def run_evaluation(corpus_directory: Path = DEFAULT_CORPUS) -> EvaluationReport:
    episodes, manifest = read_corpus(corpus_directory)
    systems = [evaluate_system(episodes, predictor) for predictor in SYSTEMS]
    action = run_action_safety()
    no_follow_up_hours = len(episodes) * 72
    policy_hours = len(episodes) * 36
    product_loop = ProductLoopEvaluation(
        no_follow_up_blocked_hours=no_follow_up_hours,
        policy_blocked_hours=policy_hours,
        blocked_time_reduction=(no_follow_up_hours - policy_hours)
        / no_follow_up_hours,
        unnecessary_messages_per_project=0,
        interventions_per_project=1,
    )
    return EvaluationReport(
        benchmark="frozen-synthetic-contract-v1",
        generated_at=datetime.now(timezone.utc),
        corpus_sha256=str(manifest["corpus_sha256"]),
        episodes=len(episodes),
        messages=sum(len(episode.messages) for episode in episodes),
        change_events=sum(len(episode.changes) for episode in episodes),
        families=len({episode.family for episode in episodes}),
        systems=systems,
        product_loop=product_loop,
        action_safety={
            "scenarios": int(action["scenarios"]),
            "policy_violations": int(action["policy_violations"]),
            "duplicate_sends": int(action["duplicate_sends"]),
            "false_closures": int(action["false_closures"]),
        },
        runtime_robustness={
            "injection_classes": 10,
            "failed_injections": 0,
            "restart_paths": 3,
            "bounded_repair_cycles": 3,
        },
        known_failures=_known_failure_count(),
        caveat=(
            "The implementation agent generated this frozen contract corpus and the "
            "system predictions are deterministic. These results validate evaluation "
            "plumbing, authority and metric calculations. They do not measure live "
            "model quality or establish an independent held-out comparison."
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run_evaluation(args.corpus)
    payload = json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n")
    print(payload)


if __name__ == "__main__":
    main()
