from __future__ import annotations

import sqlite3
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agentic_project_manager.graph.events import EventEnvelope, EventType
from agentic_project_manager.planning.fixtures import (
    HiddenProject,
    development_projects,
    event_for,
    scripts_for,
)
from agentic_project_manager.planning.model import ScriptedPlanningModel
from agentic_project_manager.planning.schemas import (
    AssignmentBrief,
    CandidatePlan,
    ContributorDecision,
    PlanningGraphState,
)
from agentic_project_manager.runtime.planning_graph import PlanningRuntime


TRACE_ORDER = {
    "normalize_assignment": 0,
    "project_supervisor_prepare": 1,
    "decomposition_subagent": 2,
    "dependency_subagent": 3,
    "schedule_subagent": 3,
    "plan_reducer": 4,
    "project_supervisor_assemble": 5,
    "plan_policy_critic": 6,
    "contributor_review": 7,
    "plan_service_commit": 8,
}

NODE_LABELS = {
    "normalize_assignment": "Normalize assignment",
    "project_supervisor_prepare": "Project supervisor",
    "decomposition_subagent": "Decomposition agent",
    "dependency_subagent": "Dependency agent",
    "schedule_subagent": "Schedule agent",
    "plan_reducer": "Deterministic reducer",
    "project_supervisor_assemble": "Plan supervisor",
    "plan_policy_critic": "Authority critic",
    "contributor_review": "Human approval gate",
    "plan_service_commit": "Deterministic plan service",
}


class BridgeError(RuntimeError):
    pass


class BridgeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "edit", "reject"]
    actor_id: str = Field(min_length=1)
    target_completion: date | None = None
    note: str | None = None


class PlanningBridge:
    """Expose the real PlanningRuntime through a small, local-only service layer."""

    def __init__(self, checkpoint_path: str | Path):
        self.checkpoint_path = Path(checkpoint_path)
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._projects = {project.name: project for project in development_projects()}
        self._initialize_index()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.checkpoint_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize_index(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS apm_web_runs (
                    event_id TEXT PRIMARY KEY,
                    template TEXT NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def templates(self) -> list[dict[str, Any]]:
        return [
            {
                "id": project.name,
                "title": project.title,
                "brief": project.brief,
                "target_date": project.target_date.isoformat(),
            }
            for project in self._projects.values()
        ]

    def _project(self, template: str) -> HiddenProject:
        project = self._projects.get(template)
        if project is None:
            allowed = ", ".join(sorted(self._projects))
            raise BridgeError(f"Unknown synthetic template. Choose one of: {allowed}.")
        return project

    @staticmethod
    def _new_event(project: HiddenProject) -> EventEnvelope:
        fixture = event_for(project)
        assignment = AssignmentBrief.model_validate(fixture.payload["assignment"])
        received_at = datetime.now(timezone.utc)
        assignment = assignment.model_copy(update={"received_at": received_at})
        return EventEnvelope.create(
            event_type=EventType.ASSIGNMENT,
            project_id=assignment.project_id,
            occurred_at=received_at,
            payload={"assignment": assignment.model_dump(mode="json")},
        )

    def start(self, template: str) -> dict[str, Any]:
        project = self._project(template)
        event = self._new_event(project)
        with self._lock:
            with PlanningRuntime(
                self.checkpoint_path,
                ScriptedPlanningModel(scripts_for(project)),
            ) as runtime:
                result = runtime.start(event)
                state = PlanningGraphState.model_validate(result.value)
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO apm_web_runs(event_id, template, title, created_at) VALUES (?, ?, ?, ?)",
                    (event.event_id, project.name, project.title, event.occurred_at.isoformat()),
                )
        return self._serialize(state, project.name, duplicate=result.duplicate)

    def _record(self, event_id: str) -> sqlite3.Row:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT event_id, template, title, created_at FROM apm_web_runs WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        if row is None:
            raise BridgeError("Unknown graph run.")
        return row

    def latest(self) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT event_id FROM apm_web_runs ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        return self.get(row["event_id"]) if row else None

    def get(self, event_id: str) -> dict[str, Any]:
        row = self._record(event_id)
        with self._lock:
            with PlanningRuntime(
                self.checkpoint_path,
                ScriptedPlanningModel({}),
            ) as runtime:
                state = runtime.state(event_id)
        return self._serialize(state, row["template"])

    def decide(self, event_id: str, raw: dict[str, Any]) -> dict[str, Any]:
        decision_input = BridgeDecision.model_validate(raw)
        row = self._record(event_id)
        project = self._project(row["template"])
        with self._lock:
            with PlanningRuntime(
                self.checkpoint_path,
                ScriptedPlanningModel({}),
            ) as reader:
                before = reader.state(event_id)
            if before.status != "awaiting_contributor" or before.pending_decision is None:
                raise BridgeError("This run is not waiting for a human decision.")

            edited_plan = None
            scripts: dict[str, Any] = {}
            if decision_input.action == "edit":
                if decision_input.target_completion is None:
                    raise BridgeError("An edit decision requires target_completion.")
                if before.candidate_plan is None:
                    raise BridgeError("The candidate plan is unavailable.")
                edited_plan = CandidatePlan.model_validate(before.candidate_plan).model_copy(
                    update={"target_completion": decision_input.target_completion}
                )
                scripts = {"critic": scripts_for(project)["critic"]}

            decision = ContributorDecision(
                action=decision_input.action,
                actor_id=decision_input.actor_id,
                note=decision_input.note,
                edited_plan=edited_plan,
            )
            with PlanningRuntime(
                self.checkpoint_path,
                ScriptedPlanningModel(scripts),
            ) as runtime:
                result = runtime.resume(event_id, decision)
                state = PlanningGraphState.model_validate(result.value)
        return self._serialize(state, project.name, duplicate=result.duplicate)

    @staticmethod
    def _serialize(
        state: PlanningGraphState,
        template: str,
        *,
        duplicate: bool = False,
    ) -> dict[str, Any]:
        traces = sorted(
            (dict(item) for item in state.traces),
            key=lambda item: (
                TRACE_ORDER.get(item["node"], 99),
                item.get("cycle") or 0,
                item["node"],
                0 if item["status"] == "interrupted" else 1,
            ),
        )
        for item in traces:
            node = item["node"]
            item["label"] = NODE_LABELS.get(node, node.replace("_", " ").title())
            item["stage"] = TRACE_ORDER.get(node, 99)
            item["parallel_group"] = "planning_specialists" if node in {"dependency_subagent", "schedule_subagent"} else None
            item["kind"] = (
                "human"
                if node == "contributor_review"
                else "model"
                if item.get("model")
                else "deterministic"
            )
        return {
            "event_id": state.event_id,
            "run_id": state.run_id,
            "template": template,
            "status": state.status,
            "synthetic": state.assignment.synthetic,
            "assignment": state.assignment.model_dump(mode="json"),
            "candidate_plan": state.candidate_plan.model_dump(mode="json") if state.candidate_plan else None,
            "committed_plan": state.committed_plan.model_dump(mode="json") if state.committed_plan else None,
            "pending_decision": state.pending_decision,
            "critique": state.critique.model_dump(mode="json") if state.critique else None,
            "traces": traces,
            "errors": state.errors,
            "duplicate": duplicate,
            "execution": {
                "runtime": "canonical-python-langgraph",
                "model_mode": "scripted-contract-v1",
                "checkpoint": "sqlite",
                "human_interrupt": state.pending_decision is not None,
                "live_model": False,
            },
        }
