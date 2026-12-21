from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict

from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.graph.identifiers import stable_id
from agentic_project_manager.planning.fixtures import development_projects, scripts_for
from agentic_project_manager.planning.reducer import (
    assemble_candidate_plan,
    build_specialist_bundle,
)
from agentic_project_manager.planning.schemas import (
    Dependency,
    FactStatus,
    PlanFact,
    SupervisorOutput,
    WorkItem,
)
from agentic_project_manager.replanning.impact import calculate_impact
from agentic_project_manager.replanning.schemas import (
    CandidatePatch,
    ChangeKind,
    Finding,
    FindingLedger,
    MonitorRole,
    PlanSnapshot,
    ProjectChange,
)


class DynamicScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    event_type: EventType
    change: ProjectChange
    expected_monitor: MonitorRole
    expected_operation_types: set[str]
    expected_targets: set[str]


def base_plan() -> PlanSnapshot:
    project = development_projects()[0]
    scripts = scripts_for(project)
    source_ref = f"synthetic_assignment:{project.name}"
    results = [
        {"role": "decomposition", "payload": scripts["decomposition"]},
        {"role": "dependency", "payload": scripts["dependency"]},
        {"role": "schedule", "payload": scripts["schedule"]},
    ]
    bundle = build_specialist_bundle(
        results,
        allowed_evidence_refs={source_ref},
    )
    supervisor = SupervisorOutput.model_validate(scripts["supervisor_assemble"])
    candidate = assemble_candidate_plan(
        project_id=f"synthetic-{project.name}",
        proposal_id="proposal_synthetic_v1",
        bundle=bundle,
        supervisor=supervisor,
    )
    target_dates = {
        "approve_interface": date(2026, 9, 2),
        "implement_api": date(2026, 9, 8),
        "security_review": date(2026, 9, 12),
        "write_release_notes": date(2026, 9, 10),
        "deploy_api": date(2026, 9, 18),
    }
    ready_work = []
    for item in candidate.work_items:
        owner = item.owner
        if item.key == "implement_api":
            owner = PlanFact(
                value="Priya",
                status=FactStatus.CONFIRMED,
                evidence_refs=[source_ref],
            )
        ready_work.append(
            item.model_copy(
                update={
                    "owner": owner,
                    "state": "ready",
                    "target_date": target_dates[item.key],
                    "date_status": FactStatus.INFERRED,
                }
            )
        )
    candidate = candidate.model_copy(update={"work_items": ready_work})
    return PlanSnapshot(
        plan_version_id="planv_synthetic_v1",
        version=1,
        source_event_id="evt_synthetic_assignment",
        committed_at=datetime(2026, 8, 5, 10, 0, tzinfo=timezone.utc),
        committed_by="synthetic-contributor",
        plan=candidate,
    )


def _new_work_item(key: str, title: str, source_ref: str, prerequisites: list[str]) -> WorkItem:
    return WorkItem(
        key=key,
        title=title,
        description=title,
        deliverable="Synthetic API launch",
        owner=PlanFact(value=None, status=FactStatus.UNKNOWN),
        duration_days=2,
        duration_status=FactStatus.INFERRED,
        date_status=FactStatus.UNKNOWN,
        prerequisites=prerequisites,
        acceptance_criteria=[f"{title} has completion evidence"],
        critical=True,
        evidence_refs=[source_ref],
    )


def scenarios() -> list[DynamicScenario]:
    early_ref = "synthetic_event:early_completion"
    overrun_ref = "synthetic_event:duration_overrun"
    departure_ref = "synthetic_event:team_departure"
    expiry_ref = "synthetic_event:license_expiry"
    scope_ref = "synthetic_event:scope_change"
    renewal = _new_work_item("renew_reporting_license", "Renew reporting licence", expiry_ref, [])
    migration = _new_work_item("write_migration_guide", "Write migration guide", scope_ref, ["implement_api"])
    renewal_dependency = Dependency(
        key="license_renewal_approval",
        description="Licence renewal approval",
        blocked_work_item_key="deploy_api",
        required_from=PlanFact(value=None, status=FactStatus.UNKNOWN),
        critical=True,
        evidence_refs=[expiry_ref],
    )
    return [
        DynamicScenario(
            name="early_completion",
            event_type=EventType.PROGRESS,
            change=ProjectChange(
                change_kind=ChangeKind.EARLY_COMPLETION,
                summary="API implementation finished three days early",
                affected_work_item_keys=["implement_api"],
                duration_delta_days=-3,
                source_ref=early_ref,
            ),
            expected_monitor=MonitorRole.PROGRESS,
            expected_operation_types={"set_state", "shift_date", "update_target"},
            expected_targets={"implement_api", "security_review", "deploy_api"},
        ),
        DynamicScenario(
            name="duration_overrun",
            event_type=EventType.PROGRESS,
            change=ProjectChange(
                change_kind=ChangeKind.DURATION_OVERRUN,
                summary="Security review needs four extra days",
                affected_work_item_keys=["security_review"],
                duration_delta_days=4,
                source_ref=overrun_ref,
            ),
            expected_monitor=MonitorRole.PROGRESS,
            expected_operation_types={"shift_date", "update_target"},
            expected_targets={"security_review", "deploy_api"},
        ),
        DynamicScenario(
            name="team_departure",
            event_type=EventType.SYSTEM,
            change=ProjectChange(
                change_kind=ChangeKind.TEAM_DEPARTURE,
                summary="Priya leaves the synthetic project",
                affected_work_item_keys=["implement_api"],
                person="Priya",
                source_ref=departure_ref,
            ),
            expected_monitor=MonitorRole.RESOURCE,
            expected_operation_types={"reassign_owner"},
            expected_targets={"implement_api"},
        ),
        DynamicScenario(
            name="license_expiry",
            event_type=EventType.CLOCK,
            change=ProjectChange(
                change_kind=ChangeKind.LICENSE_EXPIRY,
                summary="Reporting licence expires before deployment",
                affected_work_item_keys=["deploy_api"],
                expires_on=date(2026, 8, 20),
                proposed_work_items=[renewal],
                proposed_dependencies=[renewal_dependency],
                source_ref=expiry_ref,
            ),
            expected_monitor=MonitorRole.RESOURCE,
            expected_operation_types={"add_work_item", "add_dependency"},
            expected_targets={"renew_reporting_license", "deploy_api"},
        ),
        DynamicScenario(
            name="scope_change",
            event_type=EventType.SYSTEM,
            change=ProjectChange(
                change_kind=ChangeKind.SCOPE_CHANGE,
                summary="Manager adds a migration guide to the launch",
                affected_work_item_keys=["deploy_api"],
                proposed_work_items=[migration],
                authorized_by="synthetic-manager",
                source_ref=scope_ref,
            ),
            expected_monitor=MonitorRole.SCOPE,
            expected_operation_types={"add_work_item"},
            expected_targets={"write_migration_guide"},
        ),
    ]


def event_for(scenario: DynamicScenario, *, day_offset: int = 0) -> EventEnvelope:
    occurred_at = datetime(2026, 8, 6, 9, 0, tzinfo=timezone.utc) + timedelta(days=day_offset)
    return EventEnvelope.create(
        event_type=scenario.event_type,
        project_id="synthetic-software_release",
        occurred_at=occurred_at,
        payload={"change": scenario.change.model_dump(mode="json")},
    )


def scripts_for_scenario(
    scenario: DynamicScenario,
    current_plan: PlanSnapshot,
) -> dict[str, dict[str, Any]]:
    event = event_for(scenario)
    finding = {
        "trigger": scenario.change.change_kind.value,
        "summary": scenario.change.summary,
        "affected_work_item_keys": scenario.change.affected_work_item_keys,
        "affected_dependency_keys": scenario.change.affected_dependency_keys,
        "duration_delta_days": scenario.change.duration_delta_days,
        "departed_person": scenario.change.person,
        "expires_on": (
            scenario.change.expires_on.isoformat() if scenario.change.expires_on else None
        ),
        "proposed_work_items": [
            item.model_dump(mode="json") for item in scenario.change.proposed_work_items
        ],
        "proposed_dependencies": [
            item.model_dump(mode="json") for item in scenario.change.proposed_dependencies
        ],
        "confidence": 1.0,
        "critical": True,
        "evidence_refs": [scenario.change.source_ref],
    }
    monitor_scripts = {
        role.value: {"findings": [finding] if role == scenario.expected_monitor else []}
        for role in MonitorRole
    }
    draft = Finding(
        **finding,
        finding_id=stable_id(
            "finding",
            event.event_id,
            scenario.expected_monitor.value,
            0,
            finding,
        ),
        role=scenario.expected_monitor,
        source_event_id=event.event_id,
    )
    ledger = FindingLedger(
        event_id=event.event_id,
        findings=[draft],
        monitor_roles=sorted(MonitorRole, key=lambda role: role.value),
    )
    impact = calculate_impact(
        change=scenario.change,
        current_plan=current_plan,
        ledger=ledger,
        event_date=event.occurred_at.date(),
    )
    proposal_id = stable_id("proposal", current_plan.plan_version_id, event.event_id)
    operations: list[dict[str, Any]] = []
    if scenario.name == "early_completion":
        delta = scenario.change.duration_delta_days
        operations.append({"operation": "set_state", "operation_id": "op_done", "work_item_key": "implement_api", "state": "done", "reason": scenario.change.summary})
        for key in ["security_review", "write_release_notes", "deploy_api"]:
            operations.append({"operation": "shift_date", "operation_id": f"op_shift_{key}", "work_item_key": key, "delta_days": delta, "reason": "Pull unlocked work forward"})
        operations.append({"operation": "update_target", "operation_id": "op_target", "target_date": impact.projected_target_completion.isoformat(), "reason": "Critical-path work finished early"})
    elif scenario.name == "duration_overrun":
        delta = scenario.change.duration_delta_days
        for key in ["security_review", "deploy_api"]:
            operations.append({"operation": "shift_date", "operation_id": f"op_shift_{key}", "work_item_key": key, "delta_days": delta, "reason": scenario.change.summary})
        operations.append({"operation": "update_target", "operation_id": "op_target", "target_date": impact.projected_target_completion.isoformat(), "reason": "Critical-path review overran"})
    elif scenario.name == "team_departure":
        operations.append({"operation": "reassign_owner", "operation_id": "op_reassign", "work_item_key": "implement_api", "owner": {"value": "Replacement owner required", "status": "inferred", "evidence_refs": [scenario.change.source_ref]}, "reason": scenario.change.summary})
    elif scenario.name == "license_expiry":
        operations.append({"operation": "add_work_item", "operation_id": "op_renew", "work_item": scenario.change.proposed_work_items[0].model_dump(mode="json"), "reason": scenario.change.summary})
        operations.append({"operation": "add_dependency", "operation_id": "op_renew_dep", "dependency": scenario.change.proposed_dependencies[0].model_dump(mode="json"), "reason": "Deployment depends on renewal"})
    elif scenario.name == "scope_change":
        operations.append({"operation": "add_work_item", "operation_id": "op_scope", "work_item": scenario.change.proposed_work_items[0].model_dump(mode="json"), "reason": scenario.change.summary})
    patch = CandidatePatch(
        proposal_id=proposal_id,
        base_plan_version_id=current_plan.plan_version_id,
        rationale=scenario.change.summary,
        operations=operations,
        alternatives=["Keep the current plan unchanged"],
        predicted_target_completion=impact.projected_target_completion,
    )
    return {
        **monitor_scripts,
        "replanning_supervisor": patch.model_dump(mode="json"),
        "replanning_critic": {
            "ready": True,
            "issues": [],
            "repair_instructions": [],
        },
    }
