from __future__ import annotations

from typing import Any

from agentic_project_manager.graph.identifiers import stable_id

from .schemas import (
    Finding,
    FindingLedger,
    MonitorResult,
    MonitorRole,
    PlanSnapshot,
    ProjectChange,
)


REQUIRED_MONITORS = {role for role in MonitorRole}


def merge_monitor_results(
    left: list[dict[str, Any]] | None,
    right: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    merged: dict[MonitorRole, MonitorResult] = {}
    for raw in [*(left or []), *(right or [])]:
        result = MonitorResult.model_validate(raw)
        existing = merged.get(result.role)
        if existing is not None and existing != result:
            raise ValueError(f"conflicting output from {result.role.value}")
        merged[result.role] = result
    return [merged[role].model_dump(mode="json") for role in sorted(merged, key=str)]


def build_finding_ledger(
    *,
    event_id: str,
    change: ProjectChange,
    current_plan: PlanSnapshot,
    monitor_results: list[dict[str, Any]],
) -> FindingLedger:
    results = [MonitorResult.model_validate(item) for item in monitor_results]
    roles = {result.role for result in results}
    missing = REQUIRED_MONITORS - roles
    if missing:
        raise ValueError(
            "missing monitoring outputs: "
            + ", ".join(sorted(role.value for role in missing))
        )

    work_keys = {item.key for item in current_plan.plan.work_items}
    dependency_keys = {item.key for item in current_plan.plan.dependencies}
    findings: list[Finding] = []
    for result in sorted(results, key=lambda item: item.role.value):
        for index, draft in enumerate(result.payload.findings):
            if draft.trigger != change.change_kind:
                raise ValueError("monitor finding trigger does not match the source event")
            if not set(draft.evidence_refs) <= {change.source_ref}:
                raise ValueError("monitor finding cites evidence outside the event")
            unknown_work = set(draft.affected_work_item_keys) - work_keys
            unknown_dependencies = set(draft.affected_dependency_keys) - dependency_keys
            if unknown_work:
                raise ValueError(f"finding cites unknown work items: {sorted(unknown_work)}")
            if unknown_dependencies:
                raise ValueError(
                    f"finding cites unknown dependencies: {sorted(unknown_dependencies)}"
                )
            findings.append(
                Finding(
                    **draft.model_dump(),
                    finding_id=stable_id(
                        "finding",
                        event_id,
                        result.role.value,
                        index,
                        draft.model_dump(mode="json"),
                    ),
                    role=result.role,
                    source_event_id=event_id,
                )
            )
    return FindingLedger(
        event_id=event_id,
        findings=sorted(findings, key=lambda item: item.finding_id),
        monitor_roles=sorted(roles, key=lambda role: role.value),
    )

