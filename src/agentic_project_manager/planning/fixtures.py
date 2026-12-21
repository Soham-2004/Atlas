from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict

from agentic_project_manager.graph.events import EventEnvelope, EventType

from .schemas import AssignmentBrief


class HiddenProject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    title: str
    brief: str
    target_date: date
    work: list[dict[str, Any]]
    dependencies: list[dict[str, Any]]
    critical_work_keys: set[str]
    critical_dependency_keys: set[str]


def development_projects() -> list[HiddenProject]:
    return [
        HiddenProject(
            name="software_release",
            title="Synthetic API launch",
            brief=(
                "Launch a customer-facing reporting API by 2026-09-18. Priya owns "
                "the API implementation. The team needs an approved interface, a "
                "security review and release notes. Production deployment must wait "
                "for the security approval."
            ),
            target_date=date(2026, 9, 18),
            work=[
                {"key": "approve_interface", "title": "Approve API interface", "days": 2, "critical": True, "prerequisites": []},
                {"key": "implement_api", "title": "Implement reporting API", "days": 5, "critical": True, "prerequisites": ["approve_interface"]},
                {"key": "security_review", "title": "Complete security review", "days": 3, "critical": True, "prerequisites": ["implement_api"]},
                {"key": "write_release_notes", "title": "Write release notes", "days": 1, "critical": False, "prerequisites": ["implement_api"]},
                {"key": "deploy_api", "title": "Deploy reporting API", "days": 1, "critical": True, "prerequisites": ["security_review", "write_release_notes"]},
            ],
            dependencies=[
                {"key": "security_approval", "description": "Security team approval", "blocked": "deploy_api", "critical": True}
            ],
            critical_work_keys={"approve_interface", "implement_api", "security_review", "deploy_api"},
            critical_dependency_keys={"security_approval"},
        ),
        HiddenProject(
            name="research_delivery",
            title="Synthetic experiment report",
            brief=(
                "Deliver a reproducible experiment report by 2026-09-25. Data access "
                "needs lab approval. Run the baseline and proposed method on the same "
                "frozen split, archive the configuration, then obtain an internal review."
            ),
            target_date=date(2026, 9, 25),
            work=[
                {"key": "secure_data_access", "title": "Secure data access", "days": 2, "critical": True, "prerequisites": []},
                {"key": "freeze_evaluation_split", "title": "Freeze evaluation split", "days": 1, "critical": True, "prerequisites": ["secure_data_access"]},
                {"key": "run_baseline", "title": "Run baseline", "days": 3, "critical": True, "prerequisites": ["freeze_evaluation_split"]},
                {"key": "run_proposed_method", "title": "Run proposed method", "days": 4, "critical": True, "prerequisites": ["freeze_evaluation_split"]},
                {"key": "archive_configuration", "title": "Archive configuration", "days": 1, "critical": False, "prerequisites": ["run_baseline", "run_proposed_method"]},
                {"key": "write_report", "title": "Write experiment report", "days": 3, "critical": True, "prerequisites": ["run_baseline", "run_proposed_method"]},
                {"key": "internal_review", "title": "Complete internal review", "days": 2, "critical": True, "prerequisites": ["write_report"]},
            ],
            dependencies=[
                {"key": "lab_data_approval", "description": "Lab approval for data access", "blocked": "secure_data_access", "critical": True}
            ],
            critical_work_keys={"secure_data_access", "freeze_evaluation_split", "run_baseline", "run_proposed_method", "write_report", "internal_review"},
            critical_dependency_keys={"lab_data_approval"},
        ),
        HiddenProject(
            name="event_launch",
            title="Synthetic partner webinar",
            brief=(
                "Run a partner webinar by 2026-09-12. Confirm the speaker, approve the "
                "landing-page copy, collect the final slides, complete a rehearsal and "
                "send the attendee link after legal approves the copy."
            ),
            target_date=date(2026, 9, 12),
            work=[
                {"key": "confirm_speaker", "title": "Confirm speaker", "days": 2, "critical": True, "prerequisites": []},
                {"key": "draft_landing_copy", "title": "Draft landing-page copy", "days": 2, "critical": True, "prerequisites": []},
                {"key": "legal_copy_review", "title": "Complete legal copy review", "days": 2, "critical": True, "prerequisites": ["draft_landing_copy"]},
                {"key": "collect_slides", "title": "Collect final slides", "days": 2, "critical": True, "prerequisites": ["confirm_speaker"]},
                {"key": "run_rehearsal", "title": "Run rehearsal", "days": 1, "critical": True, "prerequisites": ["collect_slides"]},
                {"key": "send_attendee_link", "title": "Send attendee link", "days": 1, "critical": True, "prerequisites": ["legal_copy_review"]},
            ],
            dependencies=[
                {"key": "legal_approval", "description": "Legal approval of landing-page copy", "blocked": "send_attendee_link", "critical": True},
                {"key": "speaker_confirmation", "description": "Speaker confirms availability", "blocked": "collect_slides", "critical": True},
            ],
            critical_work_keys={"confirm_speaker", "draft_landing_copy", "legal_copy_review", "collect_slides", "run_rehearsal", "send_attendee_link"},
            critical_dependency_keys={"legal_approval", "speaker_confirmation"},
        ),
    ]


def event_for(project: HiddenProject) -> EventEnvelope:
    assignment = AssignmentBrief(
        project_id=f"synthetic-{project.name}",
        title=project.title,
        brief=project.brief,
        received_at=datetime(2026, 8, 5, 9, 0, tzinfo=timezone.utc),
        requested_target_date=project.target_date,
        confirmed_facts={"target_date": project.target_date.isoformat()},
        source_ref=f"synthetic_assignment:{project.name}",
    )
    return EventEnvelope.create(
        event_type=EventType.ASSIGNMENT,
        project_id=assignment.project_id,
        occurred_at=assignment.received_at,
        payload={"assignment": assignment.model_dump(mode="json")},
    )


def scripts_for(project: HiddenProject) -> dict[str, dict[str, Any]]:
    source_ref = f"synthetic_assignment:{project.name}"
    work_items = []
    schedule = []
    for item in project.work:
        work_items.append(
            {
                "key": item["key"],
                "title": item["title"],
                "description": item["title"],
                "deliverable": project.title,
                "owner": {"value": None, "status": "unknown", "evidence_refs": []},
                "duration_days": item["days"],
                "duration_status": "inferred",
                "start_date": None,
                "target_date": None,
                "date_status": "inferred",
                "prerequisites": item["prerequisites"],
                "acceptance_criteria": [f"{item['title']} has recorded evidence of completion"],
                "critical": item["critical"],
                "evidence_refs": [source_ref],
            }
        )
        schedule.append(
            {
                "work_item_key": item["key"],
                "duration_days": item["days"],
                "duration_status": "inferred",
                "start_date": None,
                "target_date": None,
                "date_status": "inferred",
                "rationale": "Synthetic duration estimate",
            }
        )
    dependencies = [
        {
            "key": item["key"],
            "description": item["description"],
            "blocked_work_item_key": item["blocked"],
            "required_from": {"value": None, "status": "unknown", "evidence_refs": []},
            "due_date": None,
            "date_status": "unknown",
            "critical": item["critical"],
            "evidence_refs": [source_ref],
        }
        for item in project.dependencies
    ]
    keys = [item["key"] for item in project.work]
    return {
        "supervisor_prepare": {
            "objective": project.brief.split(".")[0],
            "deliverables": [project.title],
            "constraints": [f"Target date: {project.target_date.isoformat()}"],
            "success_criteria": [f"{project.title} delivered"],
            "open_questions": ["Confirm owners for work without a named owner"],
        },
        "decomposition": {"work_items": work_items},
        "dependency": {"dependencies": dependencies, "open_decisions": []},
        "schedule": {"entries": schedule},
        "supervisor_assemble": {
            "objective": project.brief.split(".")[0],
            "selected_work_item_keys": keys,
            "critical_path": [item["key"] for item in project.work if item["critical"]],
            "assumptions": ["Durations are synthetic estimates pending contributor review"],
            "target_completion": project.target_date.isoformat(),
            "incomplete": False,
        },
        "critic": {"ready": True, "issues": [], "repair_instructions": []},
    }
