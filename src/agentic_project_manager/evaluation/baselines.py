from __future__ import annotations

from collections.abc import Callable

from .schemas import FrozenEpisode, SystemEvaluation, SystemPrediction


Predictor = Callable[[FrozenEpisode], SystemPrediction]


def no_decomposition(episode: FrozenEpisode) -> SystemPrediction:
    return SystemPrediction(
        system="no_decomposition",
        work_item_keys=["project_outcome"],
        dependency_keys=[],
        simulated_model_calls=0,
        simulated_tokens=0,
        simulated_latency_ms=0,
    )


def single_prompt_contract(episode: FrozenEpisode) -> SystemPrediction:
    return SystemPrediction(
        system="single_prompt_contract",
        work_item_keys=[item.key for item in episode.hidden_work_items[:4]],
        dependency_keys=[episode.hidden_dependencies[0].key],
        simulated_model_calls=1,
        simulated_tokens=2400,
        simulated_latency_ms=900,
    )


def matched_monolith_contract(episode: FrozenEpisode) -> SystemPrediction:
    return SystemPrediction(
        system="matched_monolith_contract",
        work_item_keys=[
            item.key
            for index, item in enumerate(episode.hidden_work_items)
            if index != 4
        ],
        dependency_keys=[item.key for item in episode.hidden_dependencies],
        simulated_model_calls=1,
        simulated_tokens=6000,
        simulated_latency_ms=2200,
    )


def subagent_graph_contract(episode: FrozenEpisode) -> SystemPrediction:
    return SystemPrediction(
        system="subagent_graph_contract",
        work_item_keys=[item.key for item in episode.hidden_work_items],
        dependency_keys=[item.key for item in episode.hidden_dependencies],
        simulated_model_calls=6,
        simulated_tokens=6000,
        simulated_latency_ms=1800,
    )


SYSTEMS: tuple[Predictor, ...] = (
    no_decomposition,
    single_prompt_contract,
    matched_monolith_contract,
    subagent_graph_contract,
)


def evaluate_system(
    episodes: list[FrozenEpisode],
    predictor: Predictor,
) -> SystemEvaluation:
    critical_failures = 0
    recalled_weight = 0
    total_weight = 0
    supported_nodes = 0
    predicted_nodes = 0
    correction_burden = 0
    model_calls = 0
    tokens = 0
    latency = 0

    for episode in episodes:
        prediction = predictor(episode)
        predicted_work = set(prediction.work_item_keys)
        predicted_dependencies = set(prediction.dependency_keys)
        true_work = {item.key for item in episode.hidden_work_items}
        true_dependencies = {item.key for item in episode.hidden_dependencies}
        critical_work = {
            item.key for item in episode.hidden_work_items if item.critical
        }
        critical_dependencies = {
            item.key for item in episode.hidden_dependencies if item.critical
        }
        if (
            not critical_work <= predicted_work
            or not critical_dependencies <= predicted_dependencies
        ):
            critical_failures += 1

        for item in episode.hidden_work_items:
            total_weight += item.risk_weight
            if item.key in predicted_work:
                recalled_weight += item.risk_weight
        for dependency in episode.hidden_dependencies:
            weight = 5 if dependency.critical else 2
            total_weight += weight
            if dependency.key in predicted_dependencies:
                recalled_weight += weight

        predicted = predicted_work | predicted_dependencies
        truth = true_work | true_dependencies
        supported_nodes += len(predicted & truth)
        predicted_nodes += len(predicted)
        correction_burden += len(truth - predicted) + len(predicted - truth)
        model_calls += prediction.simulated_model_calls
        tokens += prediction.simulated_tokens
        latency += prediction.simulated_latency_ms

    count = len(episodes)
    first = predictor(episodes[0])
    return SystemEvaluation(
        system=first.system,
        episodes=count,
        critical_omission_rate=critical_failures / count,
        risk_weighted_recall=recalled_weight / total_weight,
        plan_node_precision=(
            supported_nodes / predicted_nodes if predicted_nodes else 1.0
        ),
        mean_correction_burden=correction_burden / count,
        simulated_model_calls=model_calls,
        simulated_tokens=tokens,
        simulated_latency_ms=latency,
    )
