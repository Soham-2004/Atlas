from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FactStatus(str, Enum):
    CONFIRMED = "confirmed"
    INFERRED = "inferred"
    UNKNOWN = "unknown"


class PlanFact(StrictModel):
    value: str | None = None
    status: FactStatus
    evidence_refs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_support(self) -> "PlanFact":
        if self.status == FactStatus.UNKNOWN and self.value is not None:
            raise ValueError("unknown facts cannot carry a value")
        if self.status == FactStatus.CONFIRMED and not self.evidence_refs:
            raise ValueError("confirmed facts require an evidence reference")
        return self


class AssignmentBrief(StrictModel):
    project_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    brief: str = Field(min_length=20)
    received_at: datetime
    requested_target_date: date | None = None
    confirmed_facts: dict[str, str] = Field(default_factory=dict)
    source_ref: str = Field(min_length=1)
    synthetic: Literal[True] = True


class SupervisorBrief(StrictModel):
    objective: str = Field(min_length=1)
    deliverables: list[str] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    success_criteria: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class WorkItem(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    deliverable: str = Field(min_length=1)
    owner: PlanFact
    duration_days: int | None = Field(default=None, ge=1, le=120)
    duration_status: FactStatus = FactStatus.INFERRED
    start_date: date | None = None
    target_date: date | None = None
    date_status: FactStatus = FactStatus.UNKNOWN
    prerequisites: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(min_length=1)
    critical: bool = False
    evidence_refs: list[str] = Field(min_length=1)
    state: Literal[
        "proposed",
        "ready",
        "in_progress",
        "waiting",
        "blocked",
        "done",
        "superseded",
        "cancelled",
    ] = "proposed"


class Dependency(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    description: str = Field(min_length=1)
    blocked_work_item_key: str
    required_from: PlanFact
    due_date: date | None = None
    date_status: FactStatus = FactStatus.UNKNOWN
    critical: bool = False
    evidence_refs: list[str] = Field(min_length=1)
    state: Literal[
        "detected",
        "confirmed",
        "requested",
        "waiting",
        "due",
        "overdue",
        "satisfied",
        "cancelled",
        "disputed",
    ] = "detected"


class OpenDecision(StrictModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    question: str = Field(min_length=1)
    affects_work_item_keys: list[str] = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)


class ScheduleEntry(StrictModel):
    work_item_key: str
    duration_days: int = Field(ge=1, le=120)
    duration_status: FactStatus = FactStatus.INFERRED
    start_date: date | None = None
    target_date: date | None = None
    date_status: FactStatus
    rationale: str = Field(min_length=1)


class DecompositionOutput(StrictModel):
    work_items: list[WorkItem] = Field(min_length=1)


class DependencyOutput(StrictModel):
    dependencies: list[Dependency] = Field(default_factory=list)
    open_decisions: list[OpenDecision] = Field(default_factory=list)


class ScheduleOutput(StrictModel):
    entries: list[ScheduleEntry] = Field(min_length=1)


class SpecialistResult(StrictModel):
    role: Literal["decomposition", "dependency", "schedule"]
    payload: dict[str, Any]


class SpecialistBundle(StrictModel):
    work_items: list[WorkItem]
    dependencies: list[Dependency]
    open_decisions: list[OpenDecision]
    schedule: list[ScheduleEntry]


class SupervisorOutput(StrictModel):
    objective: str = Field(min_length=1)
    selected_work_item_keys: list[str] = Field(min_length=1)
    critical_path: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    target_completion: date | None = None
    incomplete: bool = False


class CandidatePlan(StrictModel):
    project_id: str
    proposal_id: str
    objective: str
    work_items: list[WorkItem] = Field(min_length=1)
    dependencies: list[Dependency] = Field(default_factory=list)
    open_decisions: list[OpenDecision] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    critical_path: list[str] = Field(default_factory=list)
    target_completion: date | None = None
    incomplete: bool = False


class CritiqueIssue(StrictModel):
    code: str = Field(min_length=1)
    severity: Literal["blocking", "warning"]
    message: str = Field(min_length=1)
    affected_keys: list[str] = Field(default_factory=list)


class Critique(StrictModel):
    ready: bool
    issues: list[CritiqueIssue] = Field(default_factory=list)
    repair_instructions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_ready(self) -> "Critique":
        if self.ready and any(issue.severity == "blocking" for issue in self.issues):
            raise ValueError("a ready plan cannot contain blocking issues")
        return self


class ContributorDecision(StrictModel):
    action: Literal["approve", "edit", "reject"]
    actor_id: str = Field(min_length=1)
    note: str | None = None
    edited_plan: CandidatePlan | None = None

    @model_validator(mode="after")
    def check_edit(self) -> "ContributorDecision":
        if self.action == "edit" and self.edited_plan is None:
            raise ValueError("edit decisions require edited_plan")
        if self.action != "edit" and self.edited_plan is not None:
            raise ValueError("only edit decisions can carry edited_plan")
        return self


class PlanVersion(StrictModel):
    plan_version_id: str
    version: Literal[1] = 1
    source_event_id: str
    committed_at: datetime
    committed_by: str
    plan: CandidatePlan


class PlanningGraphState(StrictModel):
    event: dict[str, Any]
    assignment: AssignmentBrief
    event_id: str
    run_id: str
    proposal_id: str
    route: Literal["planning"] = "planning"
    status: str
    supervisor_brief: SupervisorBrief | None = None
    specialist_results: list[SpecialistResult] = Field(default_factory=list)
    specialist_bundle: SpecialistBundle | None = None
    supervisor_output: SupervisorOutput | None = None
    candidate_plan: CandidatePlan | None = None
    critique: Critique | None = None
    critique_cycles: int = Field(default=0, ge=0, le=3)
    review_round: int = Field(default=0, ge=0)
    pending_decision: dict[str, Any] | None = None
    human_decision: ContributorDecision | None = None
    committed_plan: PlanVersion | None = None
    processed_event_ids: list[str] = Field(default_factory=list)
    traces: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
