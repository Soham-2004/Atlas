from __future__ import annotations

from typing import Any

from .schemas import (
    CandidatePlan,
    DecompositionOutput,
    DependencyOutput,
    ScheduleOutput,
    SpecialistBundle,
    SpecialistResult,
    SupervisorOutput,
)


def merge_specialist_results(
    left: list[dict[str, Any]] | None,
    right: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged: dict[str, SpecialistResult] = {}
    for raw in [*(left or []), *(right or [])]:
        result = SpecialistResult.model_validate(raw)
        existing = merged.get(result.role)
        if existing is not None and existing != result:
            raise ValueError(f"conflicting {result.role} outputs")
        merged[result.role] = result
    return [merged[role].model_dump(mode="json") for role in sorted(merged)]


def build_specialist_bundle(
    results: list[dict[str, Any]],
    *,
    allowed_evidence_refs: set[str] | None = None,
) -> SpecialistBundle:
    by_role = {item.role: item for item in map(SpecialistResult.model_validate, results)}
    missing = {"decomposition", "dependency", "schedule"} - set(by_role)
    if missing:
        raise ValueError(f"missing specialist outputs: {', '.join(sorted(missing))}")

    decomposition = DecompositionOutput.model_validate(by_role["decomposition"].payload)
    dependency = DependencyOutput.model_validate(by_role["dependency"].payload)
    schedule = ScheduleOutput.model_validate(by_role["schedule"].payload)

    work_by_key = {item.key: item for item in decomposition.work_items}
    if len(work_by_key) != len(decomposition.work_items):
        raise ValueError("duplicate work-item keys")
    for item in decomposition.work_items:
        unknown = set(item.prerequisites) - set(work_by_key)
        if unknown:
            raise ValueError(f"{item.key} has unknown prerequisites: {sorted(unknown)}")
        if allowed_evidence_refs is not None:
            if not set(item.evidence_refs) <= allowed_evidence_refs:
                raise ValueError(f"{item.key} cites evidence outside the assignment")
            if not set(item.owner.evidence_refs) <= allowed_evidence_refs:
                raise ValueError(f"{item.key} owner cites evidence outside the assignment")
    for item in dependency.dependencies:
        if item.blocked_work_item_key not in work_by_key:
            raise ValueError(f"dependency {item.key} blocks an unknown work item")
        if allowed_evidence_refs is not None:
            if not set(item.evidence_refs) <= allowed_evidence_refs:
                raise ValueError(f"dependency {item.key} cites evidence outside the assignment")
            if not set(item.required_from.evidence_refs) <= allowed_evidence_refs:
                raise ValueError(
                    f"dependency {item.key} owner cites evidence outside the assignment"
                )
    for item in dependency.open_decisions:
        unknown = set(item.affects_work_item_keys) - set(work_by_key)
        if unknown:
            raise ValueError(f"decision {item.key} affects unknown work items")

    schedule_by_key = {entry.work_item_key: entry for entry in schedule.entries}
    if set(schedule_by_key) != set(work_by_key):
        raise ValueError("schedule must contain one entry for every work item")

    scheduled = []
    for key in sorted(work_by_key):
        item = work_by_key[key]
        entry = schedule_by_key[key]
        scheduled.append(
            item.model_copy(
                update={
                    "duration_days": entry.duration_days,
                    "duration_status": entry.duration_status,
                    "start_date": entry.start_date,
                    "target_date": entry.target_date,
                    "date_status": entry.date_status,
                }
            )
        )
    return SpecialistBundle(
        work_items=scheduled,
        dependencies=sorted(dependency.dependencies, key=lambda item: item.key),
        open_decisions=sorted(dependency.open_decisions, key=lambda item: item.key),
        schedule=sorted(schedule.entries, key=lambda item: item.work_item_key),
    )


def assemble_candidate_plan(
    *,
    project_id: str,
    proposal_id: str,
    bundle: SpecialistBundle,
    supervisor: SupervisorOutput,
) -> CandidatePlan:
    available = {item.key: item for item in bundle.work_items}
    selected = set(supervisor.selected_work_item_keys)
    unknown = selected - set(available)
    if unknown:
        raise ValueError(f"supervisor selected unknown work items: {sorted(unknown)}")
    if not selected:
        raise ValueError("supervisor selected no work items")
    if set(supervisor.critical_path) - selected:
        raise ValueError("critical path must contain selected work items only")

    dependencies = [
        item for item in bundle.dependencies if item.blocked_work_item_key in selected
    ]
    decisions = [
        item
        for item in bundle.open_decisions
        if any(key in selected for key in item.affects_work_item_keys)
    ]
    return CandidatePlan(
        project_id=project_id,
        proposal_id=proposal_id,
        objective=supervisor.objective,
        work_items=[available[key] for key in sorted(selected)],
        dependencies=dependencies,
        open_decisions=decisions,
        assumptions=supervisor.assumptions,
        critical_path=supervisor.critical_path,
        target_completion=supervisor.target_completion,
        incomplete=supervisor.incomplete,
    )
