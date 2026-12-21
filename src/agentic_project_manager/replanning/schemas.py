from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentic_project_manager.planning.schemas import (
    CandidatePlan,
    Critique,
    Dependency,
    PlanFact,
    StrictModel,
    WorkItem,
)


class ChangeKind(str, Enum):
    EARLY_COMPLETION = "early_completion"
    DURATION_OVERRUN = "duration_overrun"
    DEPENDENCY_RESOLVED = "dependency_resolved"
    DEPENDENCY_BLOCKED = "dependency_blocked"
    TEAM_DEPARTURE = "team_departure"
    CAPACITY_INCREASE = "capacity_increase"
    LICENSE_EXPIRY = "license_expiry"
    SCOPE_CHANGE = "scope_change"


class ProjectChange(StrictModel):
    change_kind: ChangeKind
    summary: str = Field(min_length=1)
    affected_work_item_keys: list[str] = Field(default_factory=list)
    affected_dependency_keys: list[str] = Field(default_factory=list)
    duration_delta_days: int = Field(default=0, ge=-120, le=120)
    person: str | None = None
    expires_on: date | None = None
    proposed_work_items: list[WorkItem] = Field(default_factory=list)
    proposed_dependencies: list[Dependency] = Field(default_factory=list)
    authorized_by: str | None = None
    source_ref: str = Field(min_length=1)
    synthetic: Literal[True] = True

    @model_validator(mode="after")
    def validate_kind_fields(self) -> "ProjectChange":
        if self.change_kind == ChangeKind.EARLY_COMPLETION and self.duration_delta_days >= 0:
            raise ValueError("early completion requires a negative duration delta")
        if self.change_kind == ChangeKind.DURATION_OVERRUN and self.duration_delta_days <= 0:
            raise ValueError("duration overrun requires a positive duration delta")
        if self.change_kind == ChangeKind.TEAM_DEPARTURE and not self.person:
            raise ValueError("team departure requires a person")
        if self.change_kind == ChangeKind.LICENSE_EXPIRY and self.expires_on is None:
            raise ValueError("licence expiry requires expires_on")
        if self.change_kind == ChangeKind.SCOPE_CHANGE:
            if not self.authorized_by:
                raise ValueError("scope change requires an authorised manager")
            if not self.proposed_work_items and not self.proposed_dependencies:
                raise ValueError("scope change requires a proposed graph change")
        return self


class MonitorRole(str, Enum):
    PROGRESS = "progress_variance"
    COMMUNICATION = "dependency_communication"
    RESOURCE = "resource_constraint"
    SCOPE = "scope_change"


class FindingDraft(StrictModel):
    trigger: ChangeKind
    summary: str = Field(min_length=1)
    affected_work_item_keys: list[str] = Field(default_factory=list)
    affected_dependency_keys: list[str] = Field(default_factory=list)
    duration_delta_days: int = Field(default=0, ge=-120, le=120)
    departed_person: str | None = None
    expires_on: date | None = None
    proposed_work_items: list[WorkItem] = Field(default_factory=list)
    proposed_dependencies: list[Dependency] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    critical: bool = False
    evidence_refs: list[str] = Field(min_length=1)


class MonitorOutput(StrictModel):
    findings: list[FindingDraft] = Field(default_factory=list)


class MonitorResult(StrictModel):
    role: MonitorRole
    status: Literal["ok", "error"] = "ok"
    payload: MonitorOutput = Field(default_factory=MonitorOutput)
    error: str | None = None

    @model_validator(mode="after")
    def validate_status(self) -> "MonitorResult":
        if self.status == "ok" and self.error is not None:
            raise ValueError("successful monitor output cannot contain an error")
        if self.status == "error" and not self.error:
            raise ValueError("failed monitor output must name its error")
        return self


class Finding(FindingDraft):
    finding_id: str
    role: MonitorRole
    source_event_id: str


class FindingLedger(StrictModel):
    event_id: str
    findings: list[Finding]
    monitor_roles: list[MonitorRole]


class ImpactReport(StrictModel):
    impact_id: str
    base_plan_version_id: str
    finding_ids: list[str]
    directly_affected_work_item_keys: list[str]
    downstream_work_item_keys: list[str]
    affected_dependency_keys: list[str]
    orphaned_work_item_keys: list[str]
    completed_work_item_keys: list[str]
    proposed_new_work_item_keys: list[str]
    projected_completion_delta_days: int
    current_target_completion: date | None = None
    projected_target_completion: date | None = None
    slack_delta_by_work_item: dict[str, int] = Field(default_factory=dict)
    critical_path: list[str] = Field(default_factory=list)
    requires_front_loading: bool = False
    days_to_constraint: int | None = None


class SetStateOperation(StrictModel):
    operation: Literal["set_state"]
    operation_id: str
    work_item_key: str
    state: Literal["done", "superseded", "cancelled", "blocked", "waiting"]
    reason: str


class ShiftDateOperation(StrictModel):
    operation: Literal["shift_date"]
    operation_id: str
    work_item_key: str
    delta_days: int = Field(ge=-120, le=120)
    reason: str


class ReassignOwnerOperation(StrictModel):
    operation: Literal["reassign_owner"]
    operation_id: str
    work_item_key: str
    owner: PlanFact
    reason: str


class AddWorkItemOperation(StrictModel):
    operation: Literal["add_work_item"]
    operation_id: str
    work_item: WorkItem
    reason: str


class AddDependencyOperation(StrictModel):
    operation: Literal["add_dependency"]
    operation_id: str
    dependency: Dependency
    reason: str


class UpdateTargetOperation(StrictModel):
    operation: Literal["update_target"]
    operation_id: str
    target_date: date
    reason: str


PatchOperation = Annotated[
    Union[
        SetStateOperation,
        ShiftDateOperation,
        ReassignOwnerOperation,
        AddWorkItemOperation,
        AddDependencyOperation,
        UpdateTargetOperation,
    ],
    Field(discriminator="operation"),
]


class CandidatePatch(StrictModel):
    proposal_id: str
    base_plan_version_id: str
    rationale: str = Field(min_length=1)
    operations: list[PatchOperation] = Field(min_length=1)
    alternatives: list[str] = Field(default_factory=list)
    predicted_target_completion: date | None = None
    unresolved_assumptions: list[str] = Field(default_factory=list)
    incomplete: bool = False

    @model_validator(mode="after")
    def unique_operations(self) -> "CandidatePatch":
        ids = [operation.operation_id for operation in self.operations]
        if len(ids) != len(set(ids)):
            raise ValueError("patch operation IDs must be unique")
        return self


class ManagerDecision(StrictModel):
    action: Literal["approve", "edit", "reject"]
    actor_id: str = Field(min_length=1)
    note: str | None = None
    edited_patch: CandidatePatch | None = None

    @model_validator(mode="after")
    def validate_edit(self) -> "ManagerDecision":
        if self.action == "edit" and self.edited_patch is None:
            raise ValueError("edit decisions require edited_patch")
        if self.action != "edit" and self.edited_patch is not None:
            raise ValueError("only edit decisions can carry edited_patch")
        return self


class PlanSnapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")

    plan_version_id: str
    version: int = Field(ge=1)
    source_event_id: str
    committed_at: datetime
    committed_by: str
    plan: CandidatePlan


class ReplanPlanVersion(StrictModel):
    plan_version_id: str
    version: int = Field(ge=2)
    previous_plan_version_id: str
    source_event_id: str
    committed_at: datetime
    committed_by: str
    plan: CandidatePlan
    finding_ledger: FindingLedger
    impact_report: ImpactReport
    approved_patch: CandidatePatch
    manager_decision: ManagerDecision


class ReplanningGraphState(StrictModel):
    event: dict[str, Any]
    change: ProjectChange
    current_plan: PlanSnapshot
    event_id: str
    run_id: str
    proposal_id: str
    route: Literal["monitoring"] = "monitoring"
    status: str
    monitor_results: list[MonitorResult] = Field(default_factory=list)
    finding_ledger: FindingLedger | None = None
    impact_report: ImpactReport | None = None
    candidate_patch: CandidatePatch | None = None
    critique: Critique | None = None
    critique_cycles: int = Field(default=0, ge=0, le=3)
    pending_decision: dict[str, Any] | None = None
    human_decision: ManagerDecision | None = None
    committed_plan: ReplanPlanVersion | None = None
    processed_event_ids: list[str] = Field(default_factory=list)
    traces: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
