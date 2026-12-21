from __future__ import annotations

from datetime import timedelta

from agentic_project_manager.graph.identifiers import stable_id

from .schemas import FindingLedger, ImpactReport, PlanSnapshot, ProjectChange


def _downstream(plan: PlanSnapshot, seeds: set[str]) -> set[str]:
    successors: dict[str, set[str]] = {item.key: set() for item in plan.plan.work_items}
    for item in plan.plan.work_items:
        for prerequisite in item.prerequisites:
            successors.setdefault(prerequisite, set()).add(item.key)
    seen: set[str] = set()
    frontier = list(seeds)
    while frontier:
        current = frontier.pop()
        for successor in successors.get(current, set()):
            if successor not in seen and successor not in seeds:
                seen.add(successor)
                frontier.append(successor)
    return seen


def calculate_impact(
    *,
    change: ProjectChange,
    current_plan: PlanSnapshot,
    ledger: FindingLedger,
    event_date,
) -> ImpactReport:
    direct = {
        key for finding in ledger.findings for key in finding.affected_work_item_keys
    }
    dependencies = {
        key for finding in ledger.findings for key in finding.affected_dependency_keys
    }
    downstream = _downstream(current_plan, direct)
    completed = {
        item.key for item in current_plan.plan.work_items if item.state == "done"
    }
    departed_people = {
        finding.departed_person
        for finding in ledger.findings
        if finding.departed_person is not None
    }
    orphaned = {
        item.key
        for item in current_plan.plan.work_items
        if item.owner.value in departed_people and item.state not in {"done", "cancelled"}
    }
    new_work = {
        item.key for finding in ledger.findings for item in finding.proposed_work_items
    }

    critical_path = list(current_plan.plan.critical_path)
    critical_affected = (direct | downstream) & set(critical_path)
    delta = sum(
        finding.duration_delta_days
        for finding in ledger.findings
        if set(finding.affected_work_item_keys) & (critical_affected or direct)
    )
    current_target = current_plan.plan.target_completion
    projected_target = (
        current_target + timedelta(days=delta) if current_target is not None else None
    )
    expiry_dates = [
        finding.expires_on for finding in ledger.findings if finding.expires_on is not None
    ]
    days_to_constraint = (
        min((expiry - event_date).days for expiry in expiry_dates)
        if expiry_dates
        else None
    )
    all_affected = direct | downstream | orphaned
    return ImpactReport(
        impact_id=stable_id(
            "impact", current_plan.plan_version_id, ledger.event_id, sorted(all_affected)
        ),
        base_plan_version_id=current_plan.plan_version_id,
        finding_ids=[finding.finding_id for finding in ledger.findings],
        directly_affected_work_item_keys=sorted(direct),
        downstream_work_item_keys=sorted(downstream),
        affected_dependency_keys=sorted(dependencies),
        orphaned_work_item_keys=sorted(orphaned),
        completed_work_item_keys=sorted(completed),
        proposed_new_work_item_keys=sorted(new_work),
        projected_completion_delta_days=delta,
        current_target_completion=current_target,
        projected_target_completion=projected_target,
        slack_delta_by_work_item={key: -delta for key in sorted(all_affected)},
        critical_path=critical_path,
        requires_front_loading=bool(expiry_dates),
        days_to_constraint=days_to_constraint,
    )

