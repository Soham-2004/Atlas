from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from agentic_project_manager.planning.fixtures import development_projects, scripts_for
from agentic_project_manager.planning.reducer import build_specialist_bundle
from agentic_project_manager.planning.schemas import (
    AssignmentBrief,
    PlanFact,
    SpecialistResult,
)


def test_confirmed_fact_requires_evidence() -> None:
    with pytest.raises(ValidationError):
        PlanFact(value="Priya", status="confirmed", evidence_refs=[])


def test_assignment_must_be_synthetic() -> None:
    with pytest.raises(ValidationError):
        AssignmentBrief(
            project_id="private-project",
            title="Private",
            brief="This assignment contains enough text to pass length validation.",
            received_at=datetime.now(timezone.utc),
            source_ref="private",
            synthetic=False,
        )


def test_reducer_builds_one_typed_bundle() -> None:
    scripts = scripts_for(development_projects()[0])
    results = [
        SpecialistResult(role="decomposition", payload=scripts["decomposition"]).model_dump(mode="json"),
        SpecialistResult(role="dependency", payload=scripts["dependency"]).model_dump(mode="json"),
        SpecialistResult(role="schedule", payload=scripts["schedule"]).model_dump(mode="json"),
    ]
    bundle = build_specialist_bundle(results)
    assert len(bundle.work_items) == 5
    assert bundle.work_items[0].duration_days is not None


def test_reducer_rejects_unknown_dependency_target() -> None:
    scripts = scripts_for(development_projects()[0])
    scripts["dependency"]["dependencies"][0]["blocked_work_item_key"] = "missing_work"
    results = [
        {"role": "decomposition", "payload": scripts["decomposition"]},
        {"role": "dependency", "payload": scripts["dependency"]},
        {"role": "schedule", "payload": scripts["schedule"]},
    ]
    with pytest.raises(ValueError, match="unknown work item"):
        build_specialist_bundle(results)


def test_reducer_rejects_evidence_outside_assignment() -> None:
    project = development_projects()[0]
    scripts = scripts_for(project)
    scripts["decomposition"]["work_items"][0]["evidence_refs"] = ["private:siemens"]
    results = [
        {"role": "decomposition", "payload": scripts["decomposition"]},
        {"role": "dependency", "payload": scripts["dependency"]},
        {"role": "schedule", "payload": scripts["schedule"]},
    ]
    with pytest.raises(ValueError, match="outside the assignment"):
        build_specialist_bundle(
            results,
            allowed_evidence_refs={f"synthetic_assignment:{project.name}"},
        )
