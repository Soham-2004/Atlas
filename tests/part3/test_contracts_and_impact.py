from datetime import date

import pytest
from pydantic import ValidationError

from agentic_project_manager.planning.schemas import FactStatus, PlanFact
from agentic_project_manager.replanning.fixtures import (
    base_plan,
    event_for,
    scenarios,
    scripts_for_scenario,
)
from agentic_project_manager.replanning.impact import calculate_impact
from agentic_project_manager.replanning.patches import validate_patch
from agentic_project_manager.replanning.reducer import build_finding_ledger
from agentic_project_manager.replanning.schemas import (
    CandidatePatch,
    Finding,
    FindingLedger,
    MonitorRole,
    ProjectChange,
)


def scenario(name: str):
    return next(item for item in scenarios() if item.name == name)


def test_change_events_must_be_synthetic() -> None:
    with pytest.raises(ValidationError):
        ProjectChange(
            change_kind="team_departure",
            summary="Private event",
            person="Someone",
            source_ref="private",
            synthetic=False,
        )


def test_variance_delta_sign_is_validated() -> None:
    with pytest.raises(ValidationError, match="negative"):
        ProjectChange(
            change_kind="early_completion",
            summary="Wrong sign",
            duration_delta_days=2,
            source_ref="synthetic",
        )


def test_scope_change_requires_authorised_manager() -> None:
    source_ref = "synthetic_event:scope"
    work = scenarios()[-1].change.proposed_work_items
    with pytest.raises(ValidationError, match="authorised manager"):
        ProjectChange(
            change_kind="scope_change",
            summary="Add work",
            proposed_work_items=work,
            source_ref=source_ref,
        )


def test_finding_ledger_rejects_outside_evidence() -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    scripts["progress_variance"]["findings"][0]["evidence_refs"] = ["private:work"]
    results = [
        {"role": role.value, "payload": scripts[role.value]}
        for role in MonitorRole
    ]
    with pytest.raises(ValueError, match="outside the event"):
        build_finding_ledger(
            event_id=event.event_id,
            change=item.change,
            current_plan=current,
            monitor_results=results,
        )


def test_impact_engine_pulls_critical_path_forward() -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    finding_data = scripts["progress_variance"]["findings"][0]
    finding = Finding(
        **finding_data,
        finding_id="finding_test",
        role=MonitorRole.PROGRESS,
        source_event_id=event.event_id,
    )
    ledger = FindingLedger(
        event_id=event.event_id,
        findings=[finding],
        monitor_roles=list(MonitorRole),
    )
    impact = calculate_impact(
        change=item.change,
        current_plan=current,
        ledger=ledger,
        event_date=event.occurred_at.date(),
    )
    assert impact.projected_completion_delta_days == -3
    assert impact.projected_target_completion == date(2026, 9, 15)
    assert {"security_review", "deploy_api"} <= set(impact.downstream_work_item_keys)


def test_patch_cannot_touch_unaffected_work() -> None:
    current = base_plan()
    item = scenario("early_completion")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    patch = CandidatePatch.model_validate(scripts["replanning_supervisor"])
    operation = patch.operations[1].model_copy(update={"work_item_key": "approve_interface"})
    patch = patch.model_copy(update={"operations": [patch.operations[0], operation, *patch.operations[2:]]})
    finding_data = scripts["progress_variance"]["findings"][0]
    ledger = FindingLedger(
        event_id=event.event_id,
        findings=[Finding(**finding_data, finding_id="f", role=MonitorRole.PROGRESS, source_event_id=event.event_id)],
        monitor_roles=list(MonitorRole),
    )
    impact = calculate_impact(change=item.change, current_plan=current, ledger=ledger, event_date=event.occurred_at.date())
    with pytest.raises(ValueError, match="unaffected"):
        validate_patch(
            patch=patch,
            proposal_id=patch.proposal_id,
            change=item.change,
            current_plan=current,
            impact=impact,
        )


def test_patch_shift_must_match_observed_duration_delta() -> None:
    current = base_plan()
    item = scenario("duration_overrun")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    patch = CandidatePatch.model_validate(scripts["replanning_supervisor"])
    shifted = patch.operations[0].model_copy(update={"delta_days": 9})
    patch = patch.model_copy(update={"operations": [shifted, *patch.operations[1:]]})
    finding_data = scripts["progress_variance"]["findings"][0]
    ledger = FindingLedger(
        event_id=event.event_id,
        findings=[
            Finding(
                **finding_data,
                finding_id="f",
                role=MonitorRole.PROGRESS,
                source_event_id=event.event_id,
            )
        ],
        monitor_roles=list(MonitorRole),
    )
    impact = calculate_impact(
        change=item.change,
        current_plan=current,
        ledger=ledger,
        event_date=event.occurred_at.date(),
    )
    with pytest.raises(ValueError, match="observed duration delta"):
        validate_patch(
            patch=patch,
            proposal_id=patch.proposal_id,
            change=item.change,
            current_plan=current,
            impact=impact,
        )


def test_supervisor_cannot_confirm_replacement_owner() -> None:
    current = base_plan()
    item = scenario("team_departure")
    event = event_for(item)
    scripts = scripts_for_scenario(item, current)
    patch = CandidatePatch.model_validate(scripts["replanning_supervisor"])
    confirmed = PlanFact(
        value="Alex",
        status=FactStatus.CONFIRMED,
        evidence_refs=[item.change.source_ref],
    )
    operation = patch.operations[0].model_copy(update={"owner": confirmed})
    patch = patch.model_copy(update={"operations": [operation]})
    finding_data = scripts["resource_constraint"]["findings"][0]
    ledger = FindingLedger(
        event_id=event.event_id,
        findings=[Finding(**finding_data, finding_id="f", role=MonitorRole.RESOURCE, source_event_id=event.event_id)],
        monitor_roles=list(MonitorRole),
    )
    impact = calculate_impact(change=item.change, current_plan=current, ledger=ledger, event_date=event.occurred_at.date())
    with pytest.raises(ValueError, match="cannot confirm"):
        validate_patch(
            patch=patch,
            proposal_id=patch.proposal_id,
            change=item.change,
            current_plan=current,
            impact=impact,
        )
