from agentic_project_manager.replanning.benchmark import run_benchmark


def test_offline_dynamic_benchmark_passes_without_quality_claim(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = run_benchmark()
    assert result["scenarios"] == 5
    assert result["trigger_recall"] == 1
    assert result["required_operation_recall"] == 1
    assert result["affected_node_recall"] == 1
    assert result["unaffected_node_precision"] == 1
    assert result["authority_pass_rate"] == 1
    assert result["quality_claim_allowed"] is False
