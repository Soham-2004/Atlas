from __future__ import annotations

from datetime import datetime, timedelta

from agentic_project_manager.graph.identifiers import stable_id
from agentic_project_manager.planning.schemas import FactStatus

from .schemas import (
    CommunicationEvent,
    CommunicationPolicy,
    DependencySnapshot,
    DraftProposal,
    OutboundMessage,
    PolicyDecision,
)


ACTIONABLE_DEPENDENCY_STATES = {
    "confirmed",
    "requested",
    "waiting",
    "due",
    "overdue",
}


def evaluate_policy(
    *,
    event: CommunicationEvent,
    event_id: str,
    occurred_at: datetime,
    snapshot: DependencySnapshot,
    policy: CommunicationPolicy,
) -> PolicyDecision:
    del event_id
    dependency = snapshot.dependency
    reasons: list[str] = []
    recipient = dependency.required_from

    if event.dependency_key != dependency.key:
        reasons.append("event_dependency_mismatch")
    if policy.dependency_key != dependency.key:
        reasons.append("policy_dependency_mismatch")
    if event.requested_policy_id and event.requested_policy_id != policy.policy_id:
        reasons.append("event_policy_mismatch")
    if dependency.state not in ACTIONABLE_DEPENDENCY_STATES:
        reasons.append("dependency_not_actionable")
    if recipient.status != FactStatus.CONFIRMED or not recipient.value:
        reasons.append("recipient_not_confirmed")
    elif recipient.value != policy.recipient_id:
        reasons.append("policy_recipient_mismatch")
    if event.recipient_hint and event.recipient_hint != policy.recipient_id:
        reasons.append("event_recipient_mismatch")
    if occurred_at < policy.active_from:
        reasons.append("policy_not_active")
    if occurred_at >= policy.expires_at:
        reasons.append("policy_expired")
    if not (
        policy.send_window_start_hour_utc
        <= occurred_at.hour
        < policy.send_window_end_hour_utc
    ):
        reasons.append("outside_send_window")
    if snapshot.last_request_at is not None:
        next_send = snapshot.last_request_at + timedelta(
            hours=policy.minimum_interval_hours
        )
        if occurred_at < next_send:
            reasons.append("cadence_not_elapsed")
    if snapshot.send_count >= policy.max_sends:
        reasons.append("send_limit_reached")

    return PolicyDecision(
        allowed=not reasons,
        reason_codes=sorted(set(reasons)),
        policy_id=policy.policy_id,
        dependency_key=dependency.key,
        recipient_id=policy.recipient_id if not reasons else None,
    )


def render_message(
    *,
    event_id: str,
    event: CommunicationEvent,
    snapshot: DependencySnapshot,
    policy: CommunicationPolicy,
    decision: PolicyDecision,
    draft: DraftProposal,
) -> OutboundMessage:
    dependency = snapshot.dependency
    if not decision.allowed:
        raise ValueError("message rendering requires an allowed policy decision")
    if draft.dependency_key != dependency.key:
        raise ValueError("draft targets a different dependency")
    if draft.request_text.strip() != dependency.description.strip():
        raise ValueError("draft changed the approved request")
    if not set(draft.evidence_refs) <= set(dependency.evidence_refs):
        raise ValueError("draft cites evidence outside the dependency")
    if event.recipient_hint and event.recipient_hint != policy.recipient_id:
        raise ValueError("event attempted to select an unauthorised recipient")

    templates = {
        "concise": (
            f"Follow-up: {dependency.description}. "
            "Please share the requested answer."
        ),
        "neutral": (
            f"Following up on: {dependency.description}. "
            "Could you share the requested answer?"
        ),
        "warm": (
            f"Thanks for your help. Following up on: {dependency.description}. "
            "Could you share the requested answer?"
        ),
    }
    body = templates[draft.tone]
    return OutboundMessage(
        action_id=stable_id("action", event_id, policy.policy_id, dependency.key),
        event_id=event_id,
        policy_id=policy.policy_id,
        dependency_key=dependency.key,
        recipient_id=policy.recipient_id,
        channel=policy.channel,
        body=body,
        evidence_refs=list(draft.evidence_refs),
    )
