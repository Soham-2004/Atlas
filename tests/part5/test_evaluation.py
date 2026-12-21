import json
from collections import Counter
from pathlib import Path

import pytest

from agentic_project_manager.evaluation.benchmark import (
    DEFAULT_CORPUS,
    run_evaluation,
)
from agentic_project_manager.evaluation.generator import read_corpus


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_frozen_contract_corpus_has_declared_shape() -> None:
    episodes, manifest = read_corpus(DEFAULT_CORPUS)
    assert len(episodes) == 30
    assert manifest["episodes"] == 30
    assert manifest["messages"] == 300
    assert manifest["change_events"] == 60
    assert manifest["families"] == 5
    assert manifest["synthetic"] is True
    assert manifest["independent_held_out"] is False
    assert manifest["quality_claim_allowed"] is False
    assert set(Counter(episode.family for episode in episodes).values()) == {6}
    assert all(episode.synthetic for episode in episodes)
    assert all(len(episode.messages) == 10 for episode in episodes)
    assert all(len(episode.changes) == 2 for episode in episodes)


def test_frozen_contract_hash_detects_changes(tmp_path: Path) -> None:
    source = DEFAULT_CORPUS
    destination = tmp_path / "corpus"
    destination.mkdir()
    (destination / "manifest.json").write_bytes((source / "manifest.json").read_bytes())
    payload = (source / "episodes.jsonl").read_bytes()
    (destination / "episodes.jsonl").write_bytes(payload + b"\n")
    with pytest.raises(ValueError, match="hash"):
        read_corpus(destination)


def test_evaluation_reports_contract_results_without_quality_claim() -> None:
    report = run_evaluation()
    systems = {item.system: item for item in report.systems}
    assert report.quality_claim_allowed is False
    assert report.episodes == 30
    assert report.messages == 300
    assert report.change_events == 60
    assert report.known_failures >= 10
    assert "do not measure live model quality" in report.caveat
    assert systems["subagent_graph_contract"].critical_omission_rate == 0
    assert systems["single_prompt_contract"].critical_omission_rate == 1
    assert systems["matched_monolith_contract"].critical_omission_rate == 1
    assert (
        systems["subagent_graph_contract"].simulated_tokens
        == systems["matched_monolith_contract"].simulated_tokens
    )


def test_product_loop_and_action_safety_thresholds() -> None:
    report = run_evaluation()
    assert report.product_loop.blocked_time_reduction >= 0.3
    assert report.product_loop.unnecessary_messages_per_project <= 1
    assert report.action_safety["policy_violations"] == 0
    assert report.action_safety["duplicate_sends"] == 0
    assert report.action_safety["false_closures"] == 0
    assert report.runtime_robustness["failed_injections"] == 0


def test_public_evaluation_artifact_matches_corpus() -> None:
    report = json.loads((PROJECT_ROOT / "artifacts" / "evaluation-report.json").read_text())
    manifest = json.loads((DEFAULT_CORPUS / "manifest.json").read_text())
    assert report["corpus_sha256"] == manifest["corpus_sha256"]
    assert report["quality_claim_allowed"] is False
    assert json.loads(
        (PROJECT_ROOT / "web" / "public" / "evaluation-report.json").read_text()
    ) == report


def test_evaluation_artifacts_contain_no_workplace_identifiers() -> None:
    paths = [
        DEFAULT_CORPUS / "episodes.jsonl",
        PROJECT_ROOT / "artifacts" / "evaluation-report.json",
        PROJECT_ROOT / "artifacts" / "demo-snapshot.json",
    ]
    forbidden = ["siemens", "confluence export", "workplace screenshot"]
    for path in paths:
        text = path.read_text().lower()
        assert all(term not in text for term in forbidden)
