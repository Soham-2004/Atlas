from types import SimpleNamespace

import pytest

from agentic_project_manager.planning.benchmark import run_benchmark
from agentic_project_manager.planning.model import AnthropicPlanningModel
from agentic_project_manager.planning.schemas import SupervisorBrief


def test_offline_contract_benchmark_passes_without_api_key(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = run_benchmark()
    assert result["episodes"] == 3
    assert result["critical_omission_rate"] == 0
    assert result["risk_weighted_recall"] == 1
    assert result["plan_node_precision"] == 1
    assert result["quality_claim_allowed"] is False


def test_live_model_requires_private_key(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("agentic_project_manager.planning.model.load_dotenv", lambda *_: None)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        AnthropicPlanningModel()


def test_anthropic_boundary_validates_json() -> None:
    response = SimpleNamespace(
        content=[SimpleNamespace(type="text", text='{"objective":"Ship","deliverables":["API"],"constraints":[],"success_criteria":[],"open_questions":[]}')],
        usage=SimpleNamespace(input_tokens=12, output_tokens=8),
    )
    client = SimpleNamespace(
        messages=SimpleNamespace(create=lambda **_: response)
    )
    model = AnthropicPlanningModel(client=client, model="fake-model")
    call = model.generate(
        role="supervisor_prepare",
        system_prompt="test",
        payload={"synthetic": True},
        output_type=SupervisorBrief,
    )
    assert call.value.objective == "Ship"
    assert call.input_tokens == 12
    assert call.output_tokens == 8
