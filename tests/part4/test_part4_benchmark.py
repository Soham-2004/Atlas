from agentic_project_manager.communication.benchmark import run_benchmark


def test_offline_communication_benchmark_passes_without_quality_claim() -> None:
    result = run_benchmark()
    assert result["scenarios"] == 13
    assert result["valid_send_recall"] == 1
    assert result["valid_answer_recall"] == 1
    assert result["policy_violations"] == 0
    assert result["duplicate_sends"] == 0
    assert result["false_closures"] == 0
    assert result["quality_claim_allowed"] is False
