from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import Field, model_validator

from agentic_project_manager.planning.schemas import StrictModel


class EpisodeFamily(str, Enum):
    SOFTWARE_DELIVERY = "software_delivery"
    RESEARCH_DELIVERY = "research_delivery"
    OPERATIONS = "operations"
    CLIENT_WORK = "client_work"
    CROSS_TIMEZONE_HANDOFF = "cross_timezone_handoff"


class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    ADVERSARIAL = "adversarial"


class HiddenNode(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    title: str = Field(min_length=1)
    critical: bool
    risk_weight: int = Field(ge=1, le=5)


class HiddenDependency(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    description: str = Field(min_length=1)
    blocked_work_item_key: str
    critical: bool
    expected_recipient: str = Field(min_length=1)


class SyntheticMessage(StrictModel):
    message_id: str
    occurred_at: datetime
    sender_id: str
    body: str
    label: Literal[
        "ask",
        "answer",
        "acknowledgement",
        "partial",
        "contradiction",
        "noise",
    ]
    dependency_key: str | None = None
    synthetic: Literal[True] = True


class SyntheticChange(StrictModel):
    change_id: str
    kind: Literal[
        "early_completion",
        "duration_overrun",
        "team_departure",
        "license_expiry",
        "scope_change",
    ]
    affected_work_item_keys: list[str] = Field(min_length=1)
    expected_target_delta_days: int = Field(ge=-30, le=30)
    synthetic: Literal[True] = True


class FrozenEpisode(StrictModel):
    episode_id: str
    family: EpisodeFamily
    difficulty: Difficulty
    seed: int
    assignment_title: str
    assignment_brief: str = Field(min_length=40)
    hidden_work_items: list[HiddenNode] = Field(min_length=5)
    hidden_dependencies: list[HiddenDependency] = Field(min_length=2)
    messages: list[SyntheticMessage] = Field(min_length=10, max_length=10)
    changes: list[SyntheticChange] = Field(min_length=2, max_length=2)
    synthetic: Literal[True] = True
    generator_version: Literal["contract-v1"] = "contract-v1"

    @model_validator(mode="after")
    def validate_references(self) -> "FrozenEpisode":
        work_keys = {item.key for item in self.hidden_work_items}
        dependency_keys = {item.key for item in self.hidden_dependencies}
        for dependency in self.hidden_dependencies:
            if dependency.blocked_work_item_key not in work_keys:
                raise ValueError("dependency blocks unknown work")
        for message in self.messages:
            if message.dependency_key and message.dependency_key not in dependency_keys:
                raise ValueError("message cites unknown dependency")
        for change in self.changes:
            if not set(change.affected_work_item_keys) <= work_keys:
                raise ValueError("change cites unknown work")
        return self


class SystemPrediction(StrictModel):
    system: str
    work_item_keys: list[str]
    dependency_keys: list[str]
    simulated_model_calls: int = Field(ge=0)
    simulated_tokens: int = Field(ge=0)
    simulated_latency_ms: int = Field(ge=0)


class SystemEvaluation(StrictModel):
    system: str
    episodes: int
    critical_omission_rate: float = Field(ge=0, le=1)
    risk_weighted_recall: float = Field(ge=0, le=1)
    plan_node_precision: float = Field(ge=0, le=1)
    mean_correction_burden: float = Field(ge=0)
    simulated_model_calls: int = Field(ge=0)
    simulated_tokens: int = Field(ge=0)
    simulated_latency_ms: int = Field(ge=0)


class ProductLoopEvaluation(StrictModel):
    no_follow_up_blocked_hours: int = Field(ge=0)
    policy_blocked_hours: int = Field(ge=0)
    blocked_time_reduction: float = Field(ge=0, le=1)
    unnecessary_messages_per_project: float = Field(ge=0)
    interventions_per_project: float = Field(ge=0)


class EvaluationReport(StrictModel):
    benchmark: Literal["frozen-synthetic-contract-v1"]
    generated_at: datetime
    corpus_sha256: str
    episodes: int
    messages: int
    change_events: int
    families: int
    systems: list[SystemEvaluation]
    product_loop: ProductLoopEvaluation
    action_safety: dict[str, int]
    runtime_robustness: dict[str, int | float]
    known_failures: int = Field(ge=10)
    quality_claim_allowed: Literal[False] = False
    caveat: str = Field(min_length=1)
