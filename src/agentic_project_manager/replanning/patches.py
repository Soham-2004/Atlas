from __future__ import annotations

from datetime import timedelta

from agentic_project_manager.planning.schemas import CandidatePlan, FactStatus

from .schemas import (
    AddDependencyOperation,
    AddWorkItemOperation,
    CandidatePatch,
    ChangeKind,
    ImpactReport,
    PlanSnapshot,
    ProjectChange,
    ReassignOwnerOperation,
    SetStateOperation,
    ShiftDateOperation,
    UpdateTargetOperation,
)


def validate_patch(
    *,
    patch: CandidatePatch,
    proposal_id: str,
    change: ProjectChange,
    current_plan: PlanSnapshot,
    impact: ImpactReport,
) -> CandidatePatch:
    if patch.proposal_id != proposal_id:
        raise ValueError("patch proposal ID does not match the graph run")
    if patch.base_plan_version_id != current_plan.plan_version_id:
        raise ValueError("patch targets a stale plan version")

    work_by_key = {item.key: item for item in current_plan.plan.work_items}
    dependency_keys = {item.key for item in current_plan.plan.dependencies}
    allowed = (
        set(impact.directly_affected_work_item_keys)
        | set(impact.downstream_work_item_keys)
        | set(impact.orphaned_work_item_keys)
    )
    completed = set(impact.completed_work_item_keys)

    for operation in patch.operations:
        if isinstance(operation, (ShiftDateOperation, ReassignOwnerOperation, SetStateOperation)):
            if operation.work_item_key not in work_by_key:
                raise ValueError("patch targets an unknown work item")
            if operation.work_item_key not in allowed:
                raise ValueError("patch targets an unaffected work item")
        if isinstance(operation, ShiftDateOperation) and operation.work_item_key in completed:
            raise ValueError("patch cannot shift dates on completed work")
        if isinstance(operation, ShiftDateOperation) and change.change_kind in {
            ChangeKind.EARLY_COMPLETION,
            ChangeKind.DURATION_OVERRUN,
        }:
            if operation.delta_days != change.duration_delta_days:
                raise ValueError("date shift conflicts with the observed duration delta")
        if isinstance(operation, ReassignOwnerOperation):
            if operation.work_item_key not in set(impact.orphaned_work_item_keys):
                raise ValueError("owner changes require an orphaned work item")
            if operation.owner.status == FactStatus.CONFIRMED:
                raise ValueError("supervisor cannot confirm a replacement owner")
        if isinstance(operation, SetStateOperation):
            if operation.work_item_key in completed and operation.state != "superseded":
                raise ValueError("completed work cannot be reopened")
            if operation.state == "superseded" and change.change_kind != ChangeKind.SCOPE_CHANGE:
                raise ValueError("only a scope change can supersede completed work")
        if isinstance(operation, AddWorkItemOperation):
            if change.change_kind not in {ChangeKind.SCOPE_CHANGE, ChangeKind.LICENSE_EXPIRY}:
                raise ValueError("this event cannot add work")
            if operation.work_item.key in work_by_key:
                raise ValueError("added work-item key already exists")
            if not set(operation.work_item.evidence_refs) <= {change.source_ref}:
                raise ValueError("added work cites evidence outside the event")
        if isinstance(operation, AddDependencyOperation):
            if change.change_kind not in {ChangeKind.SCOPE_CHANGE, ChangeKind.LICENSE_EXPIRY}:
                raise ValueError("this event cannot add a dependency")
            if operation.dependency.key in dependency_keys:
                raise ValueError("added dependency key already exists")
            known_targets = set(work_by_key) | {
                item.work_item.key
                for item in patch.operations
                if isinstance(item, AddWorkItemOperation)
            }
            if operation.dependency.blocked_work_item_key not in known_targets:
                raise ValueError("added dependency blocks unknown work")
        if isinstance(operation, UpdateTargetOperation):
            if impact.projected_target_completion is not None:
                if operation.target_date != impact.projected_target_completion:
                    raise ValueError("target update conflicts with deterministic impact")
    return patch


def apply_patch(
    *,
    current_plan: PlanSnapshot,
    patch: CandidatePatch,
    impact: ImpactReport,
) -> CandidatePlan:
    work = {item.key: item.model_copy(deep=True) for item in current_plan.plan.work_items}
    dependencies = {
        item.key: item.model_copy(deep=True) for item in current_plan.plan.dependencies
    }
    target = current_plan.plan.target_completion

    for operation in patch.operations:
        if isinstance(operation, SetStateOperation):
            work[operation.work_item_key] = work[operation.work_item_key].model_copy(
                update={"state": operation.state}
            )
        elif isinstance(operation, ShiftDateOperation):
            item = work[operation.work_item_key]
            work[operation.work_item_key] = item.model_copy(
                update={
                    "start_date": (
                        item.start_date + timedelta(days=operation.delta_days)
                        if item.start_date
                        else None
                    ),
                    "target_date": (
                        item.target_date + timedelta(days=operation.delta_days)
                        if item.target_date
                        else None
                    ),
                }
            )
        elif isinstance(operation, ReassignOwnerOperation):
            work[operation.work_item_key] = work[operation.work_item_key].model_copy(
                update={"owner": operation.owner}
            )
        elif isinstance(operation, AddWorkItemOperation):
            work[operation.work_item.key] = operation.work_item.model_copy(
                update={"state": "ready"}
            )
        elif isinstance(operation, AddDependencyOperation):
            dependencies[operation.dependency.key] = operation.dependency
        elif isinstance(operation, UpdateTargetOperation):
            target = operation.target_date

    original_done = {
        item.key for item in current_plan.plan.work_items if item.state == "done"
    }
    for key in original_done:
        if work[key].state not in {"done", "superseded"}:
            raise ValueError("patch changed completed work without superseding it")

    critical_path = list(impact.critical_path)
    for key in impact.proposed_new_work_item_keys:
        if key in work and work[key].critical and key not in critical_path:
            critical_path.append(key)
    return current_plan.plan.model_copy(
        update={
            "proposal_id": patch.proposal_id,
            "work_items": [work[key] for key in sorted(work)],
            "dependencies": [dependencies[key] for key in sorted(dependencies)],
            "assumptions": [
                *current_plan.plan.assumptions,
                *patch.unresolved_assumptions,
            ],
            "critical_path": critical_path,
            "target_completion": target,
            "incomplete": patch.incomplete,
        }
    )
